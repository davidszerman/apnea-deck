"""Browser test: two phones, synchronisation, offline use and accounts.
Needs Playwright: pip install playwright && playwright install chromium
Run with: python tests/browser.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://localhost:8765"
SERVER = Path(__file__).resolve().parent.parent / "app" / "server.py"


def stored():
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(URL + "/api") as r:
        return json.load(r)


def shared():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8765"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            time.sleep(1)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone():
                context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", timezone_id="Europe/Paris")
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                return context, page

            context, a = phone()
            a.goto(URL)
            a.wait_for_timeout(2500)
            assert len(stored()["seances"]) == 2, "The two sample sessions are sent"
            a.fill("#moi", "Alice")
            a.locator("#moi").blur()
            a.click("text=Nouvelle séance")
            a.click("text=Apnée dynamique")
            a.fill("#ti", "Alice's session")
            assert a.input_value("#en") == "Alice"
            a.wait_for_timeout(2500)

            _, b = phone()
            b.goto(URL)
            b.wait_for_timeout(1500)
            assert any("Alice's session" in t for t in b.locator(".ligne").all_inner_texts()), "The second phone sees it"

            context.set_offline(True)
            a.reload()
            a.wait_for_timeout(1000)
            assert "Bord de bassin" in a.inner_text("h1"), "The page opens offline"
            a.locator(".ligne >> text=Modifier").first.click()
            a.fill("#ti", "Changed offline")
            a.wait_for_timeout(2000)
            assert "Changed offline" not in [s["titre"] for s in stored()["seances"]]
            context.set_offline(False)
            a.reload()
            a.wait_for_timeout(2500)
            assert "Changed offline" in [s["titre"] for s in stored()["seances"]], "The change is sent later"

            a.locator(".ligne >> text=Modifier").first.click()
            a.click("text=Imprimer, PDF ou Word")
            with a.expect_download() as download:
                a.click("text=Télécharger en Word")
            assert download.value.suggested_filename.endswith(".docx")
            assert a.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"

            # English: chosen from the browser language, and can be switched
            english = browser.new_context(viewport={"width": 384, "height": 800}, locale="en-US").new_page()
            english.on("pageerror", lambda e: errors.append(str(e)))
            english.goto(URL)
            english.wait_for_timeout(1500)
            assert english.inner_text("h1") == "Apnea Deck"
            assert any("Changed offline" in t for t in english.locator(".ligne").all_inner_texts()), "Sessions are shared across languages"
            english.click("text=New session")
            english.click("text=Static apnea")
            english.click("text=Copy the text")
            assert ", static" in english.input_value("#tx")
            english.click("text=‹ Back")
            english.click("text=‹ Back")
            english.click("text=Paste a text")
            english.fill("#imp", "# Pasted | 20:00-21:00, dynamic, instructor: Bob\n## Sets | 30\n! Watch\n> 4 starts 3:00 recovery 2:00\n## Hold | 20\n> 2 x 1:00 rest 1:00 buddies signal 0:15")
            english.click("text=Add")
            english.wait_for_timeout(2000)
            pasted = next(s for s in stored()["seances"] if s["titre"] == "Pasted")
            assert (pasted["disc"], pasted["enc"], pasted["fin"]) == ("dynamique", "Bob", "21:00")
            assert pasted["ex"][0]["ch"] == {"t": "departs", "n": 4, "dur": 180, "recup": 120}
            assert pasted["ex"][1]["ch"]["bin"] and pasted["ex"][1]["ch"]["sig"] == 15
            english.click("text=‹ Back")
            english.select_option("#langue", "fr")
            assert english.inner_text("h1") == "Bord de bassin"

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def accounts():
    url = "http://localhost:8766"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8766"}
        server = None

        def start(**settings):
            nonlocal server
            if server:
                server.kill()
                server.wait()
            server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env={**env, **settings})
            time.sleep(1)

        try:
            start()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone():
                context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", timezone_id="Europe/Paris")
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                return context, page

            def home(page):
                page.goto(url)
                page.wait_for_timeout(2500)
                return page.locator(".ligne").all_inner_texts()

            def create(page, title):
                page.click("text=Nouvelle séance")
                page.click("text=Apnée statique")
                page.fill("#ti", title)
                page.wait_for_timeout(2200)

            # Both phones share a session before accounts exist
            context, david = phone()
            home(david)
            create(david, "Shared before")
            _, bob = phone()
            assert any("Shared before" in t for t in home(bob))

            on = {"APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
            start(**on)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env={**env, **on},
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            assert any("Shared before" in t for t in home(david)), "The phone keeps its sessions while signed out"
            david.goto(f"{url}/#code={code}")
            david.fill("#mdp-password", "david's password")
            david.click("text=Enregistrer")
            david.click("text=Compte : david")
            david.click("text=‹ Retour")
            assert any("Shared before" in t for t in home(david)), "The administrator keeps what was shared"
            assert "#code" not in david.url

            home(bob)
            bob.click("text=Créer un compte")
            bob.fill("#nom", "Bob")
            bob.fill("#mdp-password", "bob's password")
            bob.click("button[type=submit]")
            bob.wait_for_selector("text=Compte : bob")
            bob.wait_for_timeout(1500)
            assert not any("Shared before" in t for t in home(bob)), "It now belongs to the administrator"
            create(bob, "Bob's session")
            assert not any("Bob's session" in t for t in home(david))

            # Signed out by the server during offline work: nothing is lost, nothing goes elsewhere
            home(david)
            david.locator(".ligne >> text=Modifier").first.click()
            context.set_offline(True)
            david.fill("#ti", "Changed offline")
            david.wait_for_timeout(2000)
            context.clear_cookies()
            context.set_offline(False)
            assert any("Changed offline" in t for t in home(david))
            assert "Reconnectez-vous" in david.inner_text(".alerte")
            david.click("text=Se connecter")
            david.fill("#nom", "bob")
            david.fill("#mdp-password", "bob's password")
            david.click("button[type=submit]")
            david.wait_for_timeout(2000)
            assert any("Changed offline" in t for t in david.locator(".ligne").all_inner_texts()), "Another account does not replace unsent changes"
            assert not any("Changed offline" in t for t in home(bob)), "They do not reach the other account"
            david.click("text=Se connecter")
            assert david.input_value("#nom") == "david"
            david.fill("#mdp-password", "david's password")
            david.click("button[type=submit]")
            david.wait_for_selector("text=Compte : david")
            david.wait_for_timeout(1500)

            # A new phone receives the change
            _, other = phone()
            home(other)
            other.click("text=Se connecter")
            other.fill("#nom", "david")
            other.fill("#mdp-password", "wrong password")
            other.click("button[type=submit]")
            other.wait_for_selector("text=Identifiant ou mot de passe incorrect.")
            other.fill("#mdp-password", "david's password")
            other.click("button[type=submit]")
            other.wait_for_selector("text=Changed offline")

            david.click("text=Compte : david")
            david.click("text=Gérer les comptes")
            david.click("text=Lien de mot de passe")
            assert "/#code=" in david.input_value("#tx")
            assert david.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"

            # Bob shares a session. A malformed one, sent without the page, must not break the others
            bob.locator(".ligne", has_text="Bob's session").locator("text=Modifier").click()
            bob.click("text=Rendre publique")
            bob.click("text=Visible par tous, sûr ?")
            bob.wait_for_selector("text=Séance publique :")
            bob.wait_for_timeout(2200)
            bob.evaluate("""async () => {
                const account = String(JSON.parse(localStorage.getItem("bassin-2")).compte.id);
                const good = {id: "x", titre: "<img src=x onerror=alert(1)>", public: true, debut: "20:00", fin: "21:00"};
                const step = ch => ({nom: "Step", cat: "Statique", min: 5, lignes: ["! Watch"], ch});
                for (const item of [{...good, ex: [step(null)]}, {id: "y", public: true}, {...good, id: "z", ex: [step({t: "departs", n: 1e9, dur: 1})]}])
                    await fetch("/api/seances/" + item.id, {method: "PUT", body: JSON.stringify(item),
                        headers: {"X-Apnea-Deck": "1", "X-Apnea-Deck-Account": account}});
            }""")
            _, visitor = phone()
            home(visitor)
            assert visitor.locator("text=par bob").count() == 2, "The malformed sessions are ignored"
            assert visitor.locator("img").count() == 0
            visitor.click("text=Bob's session")
            assert visitor.locator("text=Dupliquer dans mon compte").count() == 0
            visitor.click("text=Lancer cette séance")
            visitor.click("text=Démarrer la séance")
            visitor.wait_for_selector("#live")
            bob.evaluate("""async () => {
                const account = String(JSON.parse(localStorage.getItem("bassin-2")).compte.id);
                for (const id of ["y", "z"])
                    await fetch("/api/seances/" + id, {method: "DELETE", headers: {"X-Apnea-Deck": "1", "X-Apnea-Deck-Account": account}});
            }""")

            home(david)
            david.locator(".ligne", has_text="par bob").filter(has_text="Bob's session").locator("text=Dupliquer").click()
            assert david.input_value("#ti") == "Bob's session (copie)"
            assert david.locator("text=Séance privée").count() == 1, "The copy is private"
            david.fill("#ti", "David's version")
            david.wait_for_timeout(2200)
            rows = home(bob)
            assert any("Bob's session" in t for t in rows) and not any("David's version" in t for t in rows)
            home(david)
            david.context.set_offline(True)
            david.reload()
            david.wait_for_timeout(500)
            assert david.locator("text=par bob").count() == 2, "Public sessions stay available offline"
            david.context.set_offline(False)

            # The administrator hides it, and its creator is told
            home(david)
            david.click("text=Bob's session")
            david.click("text=Masquer pour les autres")
            david.click("button:text-is('Sûr ?')")
            david.wait_for_selector("text=masquée")
            _, visitor = phone()
            home(visitor)
            assert visitor.locator("text=par bob").count() == 1, "Only the other session is left"
            home(bob)
            bob.locator(".ligne", has_text="Bob's session").locator("text=Modifier").click()
            bob.wait_for_selector("text=Masquée par l'administrateur")
            home(bob)
            david.click(".ligne >> text=Bob's session")
            david.click("text=Afficher de nouveau")
            david.wait_for_selector("#accueil")

            # Signing out removes the sessions from the phone
            bob.click("text=Compte : bob")
            bob.click("button:text-is('Se déconnecter')")
            bob.wait_for_selector("text=Sans compte, tout reste sur ce téléphone.")
            home(bob)
            assert bob.locator(".ligne", has_text="Bob's session").locator("text=Modifier").count() == 0
            assert bob.locator("text=par bob").count() == 2, "Only what he made public is still visible"

            # Accounts turned off: the phone does not send private sessions to everyone
            start()
            home(other)
            assert "désactivés" in other.inner_text(".alerte")
            assert other.locator("text=par bob").count() == 0
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "/api") as r:
                assert json.load(r)["seances"] == []

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def main():
    # Separate servers and browsers, so both run at the same time
    with ProcessPoolExecutor(2) as pool:
        for job in [pool.submit(shared), pool.submit(accounts)]:
            job.result()
    print("OK")


if __name__ == "__main__":
    main()
