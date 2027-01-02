"""Browser test: two phones, synchronisation, offline use, accounts, e-mails and identity provider.
Needs Playwright: pip install playwright && playwright install chromium
Run with: python tests/browser.py"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree

from playwright.sync_api import sync_playwright

import provided
from fake_oidc import FakeProvider
from fake_smtp import FakeSmtp

URL = "http://localhost:8765"
SERVER = Path(__file__).resolve().parent.parent / "app" / "server.py"


def wait_until_ready(server, url):
    """A busy machine can take more than a second to start the server."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 30
    while True:
        assert server.poll() is None, "The server stopped"
        try:
            with opener.open(url + "/health", timeout=5):
                return
        except OSError:
            assert time.monotonic() < deadline, "The server does not answer"
            time.sleep(0.1)


def until(page, script, arg=None):
    """Like wait_for_function, which the security policy of the page refuses."""
    deadline = time.monotonic() + 30
    while not page.evaluate(script, arg):
        assert time.monotonic() < deadline, f"Still false: {script}"
        page.wait_for_timeout(100)


def ready(page, url=URL, lists=()):
    """Open the home page and wait until the server has answered. Until then, the page does not send anything."""
    page.goto(url)
    until(page, "!/^(Connexion au|Connecting)/.test(document.getElementById('sync')?.textContent ?? 'Connecting')")
    for name in lists:
        until(page, "name => performance.getEntriesByType('resource').some(e => e.name.endsWith(name))", arg=name)
    # The answer has arrived: leave the page the time to show it
    page.wait_for_timeout(300)


def go_home(page):
    """Back to the home page, from any page outside a running session."""
    for _ in range(9):
        if page.locator("#accueil").count():
            return page
        page.click("#onglets button >> nth=0" if page.locator("#onglets").count() else "text=/^‹ /")
    raise AssertionError("The home page is not reached")


came_from_edit = set()


def step_back(page):
    """What the back link does. The pages of the tabs have none: the first tab leads home."""
    page.click("#onglets button >> nth=0" if page.locator("#onglets").count() and not page.locator("text=/^‹ /").count() else "text=/^‹ /")
    if page in came_from_edit and page.locator("#actions").count():  # Printed or copied from the edit page
        came_from_edit.discard(page)
        page.locator("#actions button").first.click()


def tab(page, number):
    go_home(page).click(f"#onglets button >> nth={number}")
    return page


# "Imprimer" on the page of a session, "Imprimer, PDF ou Word" elsewhere
PRINT = "button:text-matches('^(Imprimer|Print)')"


def field(page, selector):
    """A setting of a session, in a block that may be folded."""
    found = page.locator(selector).first
    if not found.is_visible():
        found.locator("xpath=ancestor::details").locator("summary").click()
    return found


def view(page):
    """From the edit page of a session to its page, where its actions are."""
    button = page.locator("button:text-matches('^(Voir la séance|View the session)$')")
    came_from_edit.discard(page)
    if button.count():
        button.click()
        return True


def show_print(page):
    if view(page):
        came_from_edit.add(page)
    page.click(PRINT)


def action(page, name):
    """Touch a rare action of a session: it is behind the three dots on its page."""
    if view(page) and name in ("Copier le texte", "Copy the text", "Page sécurité"):
        came_from_edit.add(page)
    dots = page.locator("#actions [aria-expanded=false]")
    if dots.count():
        dots.click()
    page.locator(f'button:text-is("{name}")').first.click()


def open_library(page):
    return tab(page, 1)


def open_templates(page):
    open_library(page).click("#choixbib button >> nth=1")


def open_public(page):
    open_library(page).click("#choixbib button:text-matches('^(Séances publiques|Public sessions)$')")


def open_settings(page):
    return tab(page, 2)


def open_setting(page, name):
    open_settings(page).locator("button.rang", has_text=name).click()


def choose(page, field, value):
    """Change a setting, then go back to the home page."""
    open_settings(page).select_option(field, value)
    go_home(page)


def paste_page(page):
    new_session(go_home(page))
    page.click("button:text-matches('^(Coller un texte|Paste a text)$')")


def edit_row(row):
    """Open a session of the list, then change it."""
    page = row.page
    row.locator("button").last.click()
    page.click("#actions button:text-matches('^(Modifier|Edit)$')")


def new_session(page):
    """From the page of a cycle, or from the home page."""
    button = page.locator("button:text-matches('^(Nouvelle séance|New session|Créer ma première séance|Create my first session)$')")
    if not button.count():
        go_home(page)
    button.click()


def signed_in(page, name):
    page.wait_for_selector("#accueil, #reglages")
    until(page, "name => JSON.parse(localStorage.getItem('bassin-2')).compte?.name === name", arg=name)


def open_account(page, name):
    signed_in(page, name)
    open_settings(page).click(f"button:has-text(': {name}')")


def open_admin(page, name):
    """A page only the administrator has. Just after signing in, the server has not answered yet."""
    until(page, "JSON.parse(localStorage.getItem('bassin-2')).compte?.admin === true")
    open_setting(page, name)


def sent(page):
    """Wait until everything on the phone has reached the server, however slow the machine is."""
    until(page, """() => {
        const db = JSON.parse(localStorage.getItem("bassin-2")), here = new Map();
        for (const kind of ["seances", "biblio", "bilans", "modeles", "cycles", "reperes", "cyclesmodeles"])
            for (const item of db[kind] ?? []) here.set(kind + "/" + item.id, JSON.stringify(item));
        return Object.keys(db.sync).length === here.size && [...here].every(([key, value]) => db.sync[key] === value);
    }""")


# Delays the answers of the server, not what the phone sends
SLOW = "const f = fetch; window.fetch = async (u, o) => { if (!o?.method) await new Promise(r => setTimeout(r, 1500)); return f(u, o) }"


def stored():
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(URL + "/api") as r:
        return json.load(r)


def pdf_pages(path):
    """Check the structure of a PDF made by the app, and return the text of each page. A wrapped text gives several lines."""
    data = Path(path).read_bytes()
    assert data.startswith(b"%PDF-1.4") and data.endswith(b"%%EOF\n")
    start = int(re.search(rb"startxref\n(\d+)", data)[1])
    assert data[start:start + 4] == b"xref"
    for number, offset in enumerate(re.findall(rb"(\d{10}) 00000 n", data[start:]), 1):
        assert data[int(offset):].startswith(b"%d 0 obj" % number), "Right positions in the file"
    boxes = re.findall(rb"/MediaBox\[0 0 ([\d.]+) ([\d.]+)\]", data)
    assert set(boxes) == {(b"841.89", b"595.28")}, "A4 landscape"
    streams = re.findall(rb"/Length (\d+)>>\nstream\n(.*?)\nendstream", data, re.S)
    assert len(streams) == len(boxes) and all(int(size) == len(content) for size, content in streams)
    for _, content in streams:
        for x, y in re.findall(rb"rg ([\d.-]+) ([\d.-]+) Td", content):
            assert 28 <= float(x) <= 814 and 28 <= float(y) <= 567, "Inside the margins"
    return ["\n".join(bytes.fromhex(t.decode()).decode("cp1252") for t in re.findall(rb"<([0-9a-f]*)> Tj", content)) for _, content in streams]


def download(page, button):
    with page.expect_download() as result:
        page.click(f"button:text-is('{button}')")
    return result.value


def shared():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8765"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, URL)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone():
                context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", timezone_id="Europe/Paris")
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                return context, page

            context, a = phone()
            ready(a)
            assert not stored()["seances"] and not stored()["biblio"], "Provided templates are not copied"
            open_settings(a).fill("#moi", "Alice")
            a.locator("#moi").blur()
            new_session(a)
            a.click("text=Apnée dynamique")
            a.click("text=Séance vide")
            assert "Introduction" in a.locator(".carte").first.inner_text()
            a.fill("#ti", "Alice's session")
            assert a.input_value("#en") == "Alice"
            sent(a)

            _, b = phone()
            ready(b)
            assert any("Alice's session" in t for t in b.locator(".ligne").all_inner_texts()), "The second phone sees it"

            context.set_offline(True)
            a.reload()
            a.wait_for_timeout(1000)
            assert "Bord de bassin" in a.inner_text("h1"), "The page opens offline"
            edit_row(a.locator(".ligne").first)
            a.fill("#ti", "Changed offline")
            a.wait_for_timeout(2000)
            assert "Changed offline" not in [s["titre"] for s in stored()["seances"]]
            context.set_offline(False)
            ready(a)
            sent(a)
            assert "Changed offline" in [s["titre"] for s in stored()["seances"]], "The change is sent later"

            edit_row(a.locator(".ligne").first)
            show_print(a)
            with a.expect_download() as download:
                a.click("text=Télécharger en Word")
            assert download.value.suggested_filename.endswith(".docx")
            assert a.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"

            # English: chosen from the browser language, and can be switched
            english = browser.new_context(viewport={"width": 384, "height": 800}, locale="en-US").new_page()
            english.on("pageerror", lambda e: errors.append(str(e)))
            ready(english)
            assert english.inner_text("h1") == "Apnea Deck"
            assert any("Changed offline" in t for t in english.locator(".ligne").all_inner_texts()), "Sessions are shared across languages"
            new_session(english)
            english.click("text=Static apnea")
            english.click("text=Empty session")
            english.click("text=+ Custom exercise")
            english.fill("#nm", "Step")
            english.click("button:text-is('Save')")
            action(english, "Copy the text")
            assert ", static" in english.input_value("#tx")
            step_back(english)
            step_back(english)
            paste_page(english)
            english.fill("#imp", "# Pasted | 20:00-21:00, dynamic, instructor: Bob\n## Sets | 30\n! Watch\n> 4 starts 3:00 recovery 2:00\n## Hold | 20\n> 2 x 1:00 rest 1:00 buddies signal 0:15")
            english.click("text=Add")
            sent(english)
            pasted = next(s for s in stored()["seances"] if s["titre"] == "Pasted")
            assert (pasted["disc"], pasted["enc"], pasted["fin"]) == ("dynamique", "Bob", "21:00")
            assert pasted["ex"][0]["ch"] == {"t": "departs", "n": 4, "dur": 180, "recup": 120}
            assert pasted["ex"][1]["ch"]["bin"] and pasted["ex"][1]["ch"]["sig"] == 15
            step_back(english)
            choose(english, "#langue", "fr")
            assert english.inner_text("h1") == "Bord de bassin"

            # Templates, without accounts: what one phone adds is shared with the others
            ready(a)
            new_session(a)
            a.click("text=Apnée statique")
            assert a.locator("text=Demi-tours et hypercapnie").count() == 0, "Only templates of this discipline"
            a.click("text=Relaxation et statique")
            assert a.input_value("#en") == "Alice" and a.locator(".carte h3").count() == 7
            a.fill("#ti", "From a template")
            action(a, "Enregistrer comme modèle")
            a.wait_for_selector("h2:text-is('Modifier le modèle')")
            assert a.locator("#en").count() == 0 and a.locator("text=Mettre dans les communs").count() == 0
            a.fill("#ti", "My template")
            sent(a)
            assert [("enc" in m, m["titre"]) for m in stored()["modeles"]] == [(False, "My template")]
            assert "From a template" in [s["titre"] for s in stored()["seances"]]
            ready(b)
            open_templates(b)
            assert b.locator("text=My template").count() == 1

            # Choosing an exercise: everything first, filters on demand
            names = lambda: a.locator(".exrang > button:first-child").evaluate_all("l => l.map(x => x.firstChild.textContent)")
            a.goto(URL)
            edit_row(a.locator(".ligne", has_text="From a template"))
            for button, count in (("Tous", 63), ("Statique", 31), ("Dynamique", 40), ("Tous", 63)):
                if button == "Tous" and a.locator(".trois").count() == 0:
                    a.click("text=+ Exercice type")
                else:
                    a.click(f".trois >> text={button}")
                assert len(names()) == count, (button, names())
            assert a.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
            a.click("text=Canards")
            assert a.input_value("#di") == "statique", "The session keeps its discipline"

            # Dates: planning, marking as done at the end of a session, and by hand
            day = lambda n: (date.today() + timedelta(days=n)).isoformat()
            context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", timezone_id="Europe/Paris", service_workers="block")
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api**", lambda route: route.abort())
            page.clock.set_fixed_time(f"{day(0)}T11:00:00Z")
            step = {"id": "e", "nom": "Step", "cat": "Autre", "min": 5, "lignes": [], "ch": None}
            session = lambda name, **more: {"id": name, "titre": name, "note": "", "debut": "12:00", "fin": "13:00", "ex": [step], **more}
            old = {"seances": [session("undated"), session("other")], "biblio": [], "bilans": [], "modeles": [], "cours": None, "moi": "", "sync": {}}
            page.goto(URL)
            show = lambda data: (page.evaluate("d => localStorage.setItem('bassin-2', JSON.stringify(d))", data), page.reload())
            kept = lambda name: page.evaluate("n => JSON.parse(localStorage.getItem('bassin-2')).seances.find(s => s.titre === n)", name)
            heads = lambda: page.locator("#accueil > h3, #faites summary").all_inner_texts()
            show(old)
            assert heads() == [] and page.locator(".ligne").count() == 2, "Without any date, the list stays simple"
            edit_row(page.locator(".ligne", has_text="undated"))
            page.fill("#da", day(0))
            page.dispatch_event("#da", "change")
            step_back(page)
            assert page.locator("#actions").count(), "Back to the page of the session"
            step_back(page)
            assert heads() == ["Sans date"] and "Aujourd'hui" in page.locator(".ligne").first.inner_text()
            old["seances"] += [session("later", date=day(9)), session("tomorrow", date=day(1)), session("missed", date=day(-3)),
                               session("bad", date="<img src=x>", faite=7), session("today", date=day(0))]
            show(old)
            assert heads() == ["À venir", "Date passée, à confirmer", "Sans date"]
            assert page.locator("#prochaine h3").inner_text() == "today", "The next one is in a frame"
            titles = [t.removeprefix("Prochaine séance\n").split("\n")[0] for t in page.locator(".ligne").all_inner_texts()]
            assert titles == ["today", "tomorrow", "later", "missed", "undated", "other", "bad"], titles

            # Close to the start time, there is no warning, and nothing in its place
            page.locator(".ligne > button", has_text="today").first.click()
            for start, warning in (("11:30", 0), ("18:00", 1)):
                page.fill("#pd", start)
                page.dispatch_event("#pd", "change")
                assert page.locator("text=Caler le début sur maintenant").count() == warning
                assert "false" not in page.inner_text("#app")
            step_back(page)

            def run(name, end):
                page.locator(".ligne > button", has_text=name).first.click()
                notice = page.locator("text=prévue à une autre date").count()
                page.click("text=Démarrer la séance")
                page.click("text=Terminer")
                page.click(f"text={end}")
                if end == "Terminer sans bilan":
                    page.click("button:text-is('Confirmer')")
                page.wait_for_selector("#accueil")
                return notice

            assert run("today", "Enregistrer le bilan") == 0 and kept("today")["faite"] == day(0)
            assert run("missed", "Terminer sans bilan") == 1 and kept("missed")["faite"] == day(0)
            assert run("tomorrow", "Terminer sans bilan") == 1 and "faite" not in kept("tomorrow"), "A trial run does not count"
            assert heads() == ["À venir", "Sans date", "Séances réalisées (2)"]
            page.click("summary")
            edit_row(page.locator("#faites .ligne", has_text="today"))
            page.click("text=Voir le bilan")
            step_back(page)
            assert page.locator("#faites[open]").count() == 1, "The list stays open"
            edit_row(page.locator("#faites .ligne", has_text="missed"))
            page.click("text=Remettre à faire")
            assert "faite" not in kept("missed")
            page.click("text=Marquer comme faite")
            assert kept("missed")["faite"] == day(-3), "On its own date"
            page.fill("#da", day(5))
            page.dispatch_event("#da", "change")
            page.wait_for_selector("text=Marquer comme faite")
            show_print(page)
            assert page.input_value("#xd") == day(5)
            step_back(page)
            action(page, "Copier le texte")
            text = page.input_value("#tx")
            assert text.startswith(f"# missed | {day(5)}, 12:00-13:00"), text
            step_back(page)
            action(page, "Dupliquer")
            assert page.input_value("#da") == "", "A copy has no date"
            step_back(page)
            paste_page(page)
            page.fill("#imp", text.replace("missed", "pasted"))
            page.click("button:text-is('Ajouter')")
            assert (kept("pasted")["date"], kept("pasted")["debut"], kept("pasted")["note"]) == (day(5), "12:00", "")
            step_back(page)
            choose(page, "#langue", "en")
            assert heads() == ["Upcoming", "No date", "Completed sessions (1)"]
            assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
            if os.environ.get("SHOTS"):
                choose(page, "#langue", "fr")
                page.screenshot(path=os.environ["SHOTS"] + "/home.png", full_page=True)
                edit_row(page.locator("#faites .ligne").first)
                page.screenshot(path=os.environ["SHOTS"] + "/edit.png")
            context.close()

            # One field per breath-hold and per recovery
            context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block")
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api**", lambda route: route.abort())
            page.goto(URL)
            paste_page(page)
            page.fill("#imp", "\n".join((
                "# Series | 20:00-21:00, statique",
                "## Pyramid | 20", "> 8 x 1:00 repos 1:30 1:15 1:00 0:45 0:45 0:30 0:30 signal 0:15",
                "## Short | 20", "> 4 x 1:00 1:30 récup 2:00 1:45",
                "## Extra | 20", "> 2 x 1:00 1:10 1:20 rest 2:00 1:45",
                "## Pairs | 40", "> 4 x 1:00 recovery 1:00 1:10 1:20 1:30 binômes")))
            page.click("button:text-is('Ajouter')")
            timers = lambda: {e["nom"]: e["ch"] for e in page.evaluate("JSON.parse(localStorage.getItem('bassin-2')).seances[0].ex")}
            names = lambda: page.locator(".pas > b").all_inner_texts()
            values = lambda: page.locator(".pas input").evaluate_all("l => l.map(x => x.value)")
            boxes = lambda: page.locator(".coche input").evaluate_all("l => l.filter(x => x.offsetParent).map(x => x.checked)")
            edit = lambda name: page.locator(".carte", has_text=name).locator(".ouvre").click()
            save = lambda: page.click("button:text-is('Enregistrer')")
            before = timers()

            edit("Pyramid")
            assert boxes() == [True, False]
            assert names() == ["Durée de chaque apnée"] + [f"Récupération {i}" for i in range(1, 8)], names()
            assert values() == ["1:00", "1:30", "1:15", "1:00", "0:45", "0:45", "0:30", "0:30"]
            save()
            assert timers() == before, "Saving without changes keeps the same timers"
            edit("Pyramid")
            page.fill("#n", "3")
            assert values() == ["1:00", "1:30", "1:15"]
            page.fill("#n", "9")
            assert values()[-3:] == ["0:30", "0:30", "0:30"] and len(values()) == 9, "Values come back, new ones copy the last"
            page.click("text=Même récupération partout")
            assert values() == ["1:00", "1:30"]
            page.click("text=Même récupération partout")
            assert values()[1:4] == ["1:30", "1:15", "1:00"], "The others come back"
            page.click("text=Même durée partout")
            assert names()[:4] == ["Apnée 1", "Récupération 1", "Apnée 2", "Récupération 2"] and len(names()) == 17
            page.fill("[aria-label='Récupération 3'] input", "abc")
            save()
            assert "Récupération 3 : écrivez le temps comme 1:30." in page.inner_text("#app")
            page.fill("[aria-label='Récupération 3'] input", "90")
            page.click("[aria-label='Ajouter 5 secondes : Récupération 3']")
            page.click("[aria-label='Enlever 5 secondes : Apnée 2']")
            assert values()[2] == "0:55" and values()[5] == "1:35"
            page.fill("#n", "50")
            assert len(names()) == 99 and page.evaluate("document.documentElement.scrollWidth") <= 384
            page.fill("#n", "51")
            save()
            assert "entre 1 et 50" in page.inner_text("#app")
            page.fill("#n", "3")
            page.fill("#mi", "30")
            save()
            assert timers()["Pyramid"] == {**before["Pyramid"], "n": 3, "durs": [60, 55, 60], "repos": [90, 75]}, timers()["Pyramid"]

            edit("Short")
            assert values() == ["1:00", "2:00", "1:30", "1:45", "1:30", "1:45", "1:30"], "Missing values are filled in, as in the timer"
            page.click("text=Même durée partout")
            page.fill("[aria-label='Durée de chaque apnée'] input", "0:07")
            for _ in range(2):
                page.click("[aria-label='Enlever 5 secondes : Durée de chaque apnée']")
            assert values()[0] == "0:05", "The button stops at 5 seconds"
            page.click("text=Même durée partout")
            assert values()[::2] == ["0:05"] * 4, "The single value is copied everywhere"
            page.fill("#n", "1")
            assert boxes() == [] and names() == ["Durée de chaque apnée"]
            save()
            assert (timers()["Short"]["durs"], timers()["Short"]["repos"]) == ([5], [])

            edit("Extra")
            assert boxes() == [False, True] and values() == ["2:00", "1:00", "1:10"], "Values the timer never used are left out"
            step_back(page)
            edit("Pairs")
            assert boxes() == [True, False] and values() == ["1:00", "1:00", "1:10", "1:20", "1:30"]
            save()
            assert timers()["Pairs"] == before["Pairs"]
            action(page, "Copier le texte")
            assert "> 4 x 1:00 récup 1:00 1:10 1:20 1:30 binômes" in page.input_value("#tx")
            step_back(page)
            if os.environ.get("SHOTS"):
                edit("Pairs")
                page.click("text=Même durée partout")
                page.screenshot(path=os.environ["SHOTS"] + "/series.png", full_page=True)
                step_back(page)

            # A new exercise: one duration and one recovery. The timer has no recovery after the last breath-hold
            page.click("text=+ Exercice libre")
            page.fill("#nm", "New")
            page.select_option("#ty", "series")
            assert boxes() == [True, True] and values() == ["1:00", "1:00"]
            page.fill("#n", "2")
            save()
            assert (timers()["New"]["durs"], timers()["New"]["repos"]) == ([60], [60])
            assert not re.search(r"\brepos\b", page.inner_text("#app"), re.I)
            step_back(page)
            choose(page, "#langue", "en")
            edit_row(page.locator(".ligne").first)
            page.locator(".carte", has_text="Pyramid").locator(".ouvre").click()
            assert names()[:2] == ["Breath-hold 1", "Recovery 1"]
            page.set_viewport_size({"width": 320, "height": 700})
            assert page.evaluate("document.documentElement.scrollWidth") <= 320
            context.close()

            # Distances, and recoveries in counted breaths
            context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", timezone_id="Europe/Paris", service_workers="block")
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api**", lambda route: route.abort())
            page.clock.install(time=f"{day(0)}T11:00:00Z")
            page.goto(URL)
            lines = {
                "Fixed": ("> 4 x 25 50 50 75 m départ 0:10 0:20 0:30", {"t": "distances", "n": 4, "dists": [25, 50, 50, 75], "inter": [10, 20, 30]}),
                "Counted": ("> 3 x 25 m inspirations 6 1", {"t": "distances", "n": 3, "dists": [25], "insp": [6, 1]}),
                "Still": ("> 3 x 0:10 inspirations 6 5 signal 0:15", {"t": "inspirations", "n": 3, "durs": [10], "insp": [6, 5], "sig": 15}),
                "Alone": ("> 1 x 40 m", {"t": "distances", "n": 1, "dists": [40], "inter": []}),
            }
            source = "# New timers | 12:00-13:00, dynamique\n" + "\n".join(f"## {name} | 9\n{line}" for name, (line, _) in lines.items())
            paste_page(page)
            page.fill("#imp", source)
            page.click("button:text-is('Ajouter')")
            assert timers() == {name: timer for name, (_, timer) in lines.items()}, timers()
            action(page, "Copier le texte")
            assert page.input_value("#tx").split("\n", 1)[1] == source.split("\n", 1)[1]
            step_back(page)
            show_print(page)
            sheet = page.inner_text("#fiche")
            for summary in ("4 x 25 / 50 / 50 / 75 m, départs après 0:10 / 0:20 / 0:30", "3 x 25 m, inspirations 6 / 1", "3 x 0:10, inspirations 6 / 5, signal"):
                assert summary in sheet, sheet
            step_back(page)
            for name in lines:
                edit(name)
                save()
            assert timers() == {name: timer for name, (_, timer) in lines.items()}, "Saving without changes keeps the same timers"

            advice = page.locator("text=Respiration calme. Jamais d'hyperventilation.")
            edit("Fixed")
            assert names() == ["Apnée 1", "Départ 2 après", "Apnée 2", "Départ 3 après", "Apnée 3", "Départ 4 après", "Apnée 4"]
            assert not advice.is_visible()
            page.fill("[aria-label='Apnée 1'] input", "35")
            page.click("[aria-label='Diminuer : Apnée 1']")
            page.click("[aria-label='Diminuer : Apnée 1']")
            page.fill("[aria-label='Apnée 2'] input", "35")
            page.click("[aria-label='Augmenter : Apnée 2']")
            page.click("[aria-label='Augmenter : Apnée 3']")
            assert values()[::2] == ["25", "50", "75", "75"], values()
            page.fill("[aria-label='Apnée 4'] input", "501")
            save()
            assert "Indiquez une distance entre 1 et 500 m." in page.inner_text("#app")
            page.fill("[aria-label='Apnée 4'] input", "35")
            field(page, "#en").select_option("insp")
            assert advice.is_visible() and boxes() == [False, True] and values()[0] == "6"
            page.fill("[aria-label='Inspirations comptées'] input", "11")
            save()
            assert "inspirations entre 1 et 10" in page.inner_text("#app")
            page.fill("[aria-label='Inspirations comptées'] input", "10")
            page.click("[aria-label='Augmenter : Inspirations comptées']")
            assert values()[0] == "10", "The button stops at 10 breaths"
            for count in (1, 2, 8, 50):
                page.fill("#n", str(count))
                assert len(names()) == (1 if count == 1 else count + 1), count
            assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
            page.fill("#n", "4")
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + "/distances.png")
            save()
            assert timers()["Fixed"] == {"t": "distances", "n": 4, "dists": [25, 50, 75, 35], "insp": [10]}
            edit("Still")
            page.select_option("#ty", "binomes")
            assert not page.locator("#en").is_visible() and not advice.is_visible(), "Alternating buddies: time only"
            step_back(page)

            # The timers themselves
            step_back(page)
            paste_page(page)
            page.fill("#imp", source.replace("New timers", "Run"))
            page.click("button:text-is('Ajouter')")
            view(page)
            page.clock.pause_at(f"{day(0)}T12:00:00Z")
            page.click("text=Démarrer la séance")
            wait = lambda seconds: page.clock.run_for(round(seconds * 1000))
            shows = lambda: tuple(page.inner_text(i) for i in ("#phase", "#temps", "#suite", "#go"))
            following = lambda: page.click("text=Étape suivante")
            order = page.locator("text=Ne partir qu'après le signe OK du précédent, même si le chrono sonne.")

            # Not on a whole second: the screen is redrawn every 150 ms
            assert order.count() == 1 and advice.count() == 0
            page.click("#go")
            wait(4.3)
            assert shows() == ("Apnée, 25 m\n1 sur 4\nProchain départ dans", "0:06", "Ensuite : départ 2, 50 m", "Pause"), shows()
            wait(7)
            assert shows()[:2] == ("Apnée, 50 m\n2 sur 4\nProchain départ dans", "0:19"), shows()
            wait(20)
            assert shows()[:2] == ("Apnée, 50 m\n3 sur 4\nProchain départ dans", "0:29"), "Each interval has its own duration"
            page.click("#go")
            wait(60)
            assert shows()[1] == "0:29", "Paused"
            page.click("#go")
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + "/fixed.png")
            wait(34)
            assert shows() == ("Apnée, 75 m\n4 sur 4", "0:05", "Dernière phase", "Arrêter"), shows()
            page.click("#go")
            assert shows()[0] == "Séries terminées"
            following()

            assert order.count() == advice.count() == 1
            page.click("#go")
            page.click("#go")
            assert "1 sur 3" in shows()[0], "A double tap does not skip a breath-hold"
            wait(600.3)
            assert shows() == ("Apnée, 25 m\n1 sur 3", "10:00", "6 inspirations, puis départ", "Départ"), "Nothing starts without a tap"
            page.click("#saut")
            wait(60)
            assert shows()[1] == "10:00" and shows()[3] == "Démarrer", "Paused"
            page.click("#go")
            page.click("#go")
            wait(3.3)
            assert shows() == ("Apnée, 25 m\n2 sur 3", "0:03", "1 inspiration, puis départ", "Départ"), shows()
            page.click("#go")
            wait(3.3)
            assert shows() == ("Apnée, 25 m\n3 sur 3", "0:03", "Dernière phase", "Arrêter"), shows()
            page.click("text=Incident")
            page.click("text=Fermer")
            wait(30)
            assert shows()[1] == "0:03", "An incident stops the timer"
            following()

            assert order.count() == 0 and advice.count() == 1
            page.click("#go")
            wait(2.3)
            assert shows() == ("Apnée\n1 sur 3", "0:08", "Ensuite : récupération, 6 inspirations", "Pause"), shows()
            wait(608)
            assert shows() == ("Récupération\n1 sur 3", "10:00", "6 inspirations, puis départ", "Départ"), "Nothing starts without a tap"
            assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + "/breaths.png")
            page.click("#go")
            wait(12.3)
            assert shows()[:3] == ("Récupération\n2 sur 3", "0:02", "5 inspirations, puis départ"), shows()
            page.click("#go")
            wait(11)
            assert shows()[0] == "Séries terminées"

            # English, and texts that must be refused
            page.click("text=Fin")
            page.click("text=Sûr ?")
            page.click("text=Terminer sans bilan")
            page.click("text=Incident non gardé, sûr ?")
            choose(page, "#langue", "en")
            paste_page(page)
            for bad in ("2 x 0 m starts 1:00", "2 x 501 m starts 1:00", "2 x 25 m", "2 x 25 m breaths 11", "2 x 25 m breaths 0", "2 x 1:00 breaths", "2 x 1:00 breaths 6 buddies", "2 x 25 m starts abc"):
                page.fill("#imp", f"# Bad | 20:00-21:00\n## Step | 5\n> {bad}")
                page.click("button:text-is('Add')")
                assert "Timer not understood" in page.inner_text("#app"), bad
            page.fill("#imp", "# English | 20:00-21:00\n## Fixed | 9\n> 4 x 25 50 50 75 m starts 0:10 0:20 0:30\n## Counted | 9\n> 3 x 25 m breaths 6 1\n## Still | 9\n> 3 x 0:10 breaths 6 5 signal 0:15\n## Alone | 9\n> 1 x 40 m")
            english = page.input_value("#imp")
            page.click("button:text-is('Add')")
            action(page, "Copy the text")
            assert page.input_value("#tx").split("\n", 1)[1] == english.split("\n", 1)[1]
            step_back(page)
            page.locator(".carte", has_text="Counted").locator(".ouvre").click()
            assert page.locator("text=Calm breathing. Never hyperventilate.").is_visible() and "Breaths 1" in names()
            step_back(page)
            view(page)
            page.click("text=Start the session")
            assert page.locator("text=Start only after the previous diver's OK sign, even if the timer beeps.").count() == 1
            context.close()

            # A session opened before the server has answered: changes are sent without going back to the home page
            context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block")
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            ready(page)
            page.add_init_script(SLOW)
            title = lambda name: [s["titre"] for s in stored()["seances"]].count(name)
            ready(b)
            edit_row(b.locator(".ligne", has_text="From a template"))
            field(b, "#no").fill("Changed on another phone")
            sent(b)
            page.goto(URL)
            edit_row(page.locator(".ligne", has_text="From a template"))
            page.fill("#ti", "Edited early")
            sent(page)
            assert page.input_value("#ti") == "Edited early" and page.locator("#accueil").count() == 0
            assert title("Edited early") == 1 and title("From a template") == 0, "The last version sent wins"
            page.fill("#ti", "Edited again")
            sent(page)
            assert title("Edited again") == 1, "The page still edits the session that is sent"

            # The network comes back while a session is open
            page.route("**/api", lambda route: route.abort())
            page.goto(URL)
            page.wait_for_selector("text=Pas de connexion")
            edit_row(page.locator(".ligne", has_text="Edited again"))
            page.fill("#ti", "Edited without network")
            page.wait_for_timeout(1800)
            assert title("Edited without network") == 0
            page.unroute("**/api")
            page.evaluate("dispatchEvent(new Event('online'))")
            sent(page)
            assert title("Edited without network") == 1
            go_home(page)
            page.wait_for_selector("text=Enregistré en ligne.")
            context.close()

            # Data of version 1.3.0: untouched copies disappear, everything else stays, nothing is deleted
            for lang, untouched, edited in (("fr", "Fartlek", "Canards"), ("en", "Fartlek", "Duck dives")):
                old = json.loads((Path(__file__).parent / f"phone-1.3.0-{lang}.json").read_text())
                next(e for e in old["biblio"] if e["nom"] == edited)["min"] = 12
                next(s for s in old["seances"] if s["id"] == "modele-1")["fin"] = "22:15"
                context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block")
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.route("**/api**", lambda route: route.abort())
                page.goto(URL)
                page.evaluate("d => localStorage.setItem('bassin-2', JSON.stringify(d))", old)
                page.reload()
                assert page.locator(".ligne").count() == 1, "Only the edited session is left"
                open_library(page)
                assert page.locator(f"text={edited}").count() == (2 if lang == "fr" else 1)
                assert page.locator(f"text={untouched}").count() == 1
                kept = page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
                assert (len(kept["biblio"]), len(kept["seances"])) == (16, 2), "Nothing is deleted"
                context.close()

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def accounts():
    url = "http://localhost:8766"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8766"}
        server, enabled = None, False

        def start(**settings):
            nonlocal server, enabled
            enabled = "APNEA_DECK_ACCOUNTS" in settings
            if server:
                server.kill()
                server.wait()
            server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env={**env, **settings})
            wait_until_ready(server, url)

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
                ready(page, url, ("/api/public", "/api/templates") if enabled else ())
                return page.locator(".ligne").all_inner_texts()

            def create(page, title):
                new_session(page)
                page.click("text=Apnée statique")
                page.click("text=Séance vide")
                page.fill("#ti", title)
                sent(page)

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
            open_account(david, "david")
            step_back(david)
            assert any("Shared before" in t for t in home(david)), "The administrator keeps what was shared"
            assert "#code" not in david.url

            # Signed out: the account block is above the sessions, on an empty phone as on a used one
            def account_first(page):
                text = page.inner_text("#accueil")
                assert text.count("Sans compte, tout reste") == 1, text
                assert text.index("Sans compte, tout reste") < text.index("Créer un compte") < text.index("Séances\n") < text.index("Cycles"), text

            empty_context, empty = phone()
            home(empty)
            assert empty.locator("text=Créer ma première séance").count()
            account_first(empty)
            empty_context.close()

            home(bob)
            assert bob.locator(".ligne").count()
            account_first(bob)
            bob.click("text=Créer un compte")
            assert "pseudonyme" not in bob.inner_text("body") and not bob.locator("#mel, #mel-encore").count()
            tries = []
            bob.on("request", lambda r: r.url.endswith("/api/account/register") and tries.append(r.post_data))
            bob.fill("#nom", "Bob B")
            bob.fill("#mdp-password", "bob's password")
            bob.fill("#mdp-encore", "bob's passwrod")
            bob.click("button[type=submit]")
            bob.wait_for_selector("label:has(#nom) + [role=status]:has-text('Choisissez un pseudonyme, pas votre nom complet')")
            bob.fill("#nom", "Bob")
            bob.click("button[type=submit]")
            bob.wait_for_selector("text=Les deux mots de passe sont différents.")
            assert bob.evaluate("document.activeElement.id") == "mdp-encore" and bob.input_value("#mdp-password") == "bob's password"
            assert not tries, "Nothing is sent before both entries match"
            bob.fill("#mdp-encore", "bob's password")
            bob.click("button[type=submit]")
            signed_in(bob, "bob")
            bob.wait_for_timeout(1500)
            assert "Sans compte" not in go_home(bob).inner_text("#accueil")
            assert not any("Shared before" in t for t in home(bob)), "It now belongs to the administrator"
            create(bob, "Bob's session")
            assert not any("Bob's session" in t for t in home(david))

            # Signed out by the server during offline work: nothing is lost, nothing goes elsewhere
            home(david)
            edit_row(david.locator(".ligne").first)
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
            signed_in(david, "david")
            sent(david)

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

            open_account(david, "david")
            assert not david.locator("text=Gérer les comptes").count(), "With the other pages of the administrator"
            step_back(david)
            open_admin(david, "Gérer les comptes")
            david.click("text=Lien de mot de passe")
            assert "/#code=" in david.input_value("#tx")
            assert david.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"

            # Bob shares a session. A malformed one, sent without the page, must not break the others
            edit_row(bob.locator(".ligne", has_text="Bob's session"))
            bob.click("text=Rendre publique")
            bob.click("text=Visible par tous, sûr ?")
            bob.wait_for_selector("text=Séance publique :")
            sent(bob)
            bob.evaluate("""async () => {
                const account = String(JSON.parse(localStorage.getItem("bassin-2")).compte.id);
                const good = {id: "x", titre: "<img src=x onerror=alert(1)>", public: true, debut: "20:00", fin: "21:00"};
                const step = ch => ({nom: "Step", cat: "Statique", min: 5, lignes: ["! Watch"], ch});
                for (const item of [{...good, ex: [step(null), step({t: "distances", n: 2, dists: [25], insp: [6], ecart: 30}), step({t: "inspirations", n: 2, durs: [60], insp: [6]})]}, {id: "y", public: true}, {...good, id: "z", ex: [step({t: "departs", n: 1e9, dur: 1})]},
                    {...good, id: "z2", ex: [step({t: "distances", n: 2, dists: ["<b>"], inter: [60]})]}, {...good, id: "z3", ex: [step({t: "distances", n: 2, dists: [25]})]},
                    {...good, id: "z4", ex: [step({t: "inspirations", n: 2, durs: [60], insp: [99]})]},
                    {...good, id: "z5", ex: [step({t: "distances", n: 1, dists: [25], inter: [], ecart: "<b>"})]}])
                    await fetch("/api/seances/" + item.id, {method: "PUT", body: JSON.stringify(item),
                        headers: {"X-Apnea-Deck": "1", "X-Apnea-Deck-Account": account}});
            }""")
            _, visitor = phone()
            home(visitor)
            open_public(visitor)
            assert visitor.locator("text=par bob").count() == 2, "The malformed sessions are ignored"
            assert visitor.locator("img").count() == 0
            visitor.click("text=Bob's session")
            assert visitor.locator("text=Dupliquer dans mon compte").count() == 0
            visitor.click("text=Lancer cette séance")
            assert visitor.locator("#actions button").all_inner_texts() == ["Imprimer"], "Not their session: no template nor copy from here"
            visitor.click("text=Démarrer la séance")
            visitor.wait_for_selector("#live")
            bob.evaluate("""async () => {
                const account = String(JSON.parse(localStorage.getItem("bassin-2")).compte.id);
                for (const id of ["y", "z", "z2", "z3", "z4", "z5"])
                    await fetch("/api/seances/" + id, {method: "DELETE", headers: {"X-Apnea-Deck": "1", "X-Apnea-Deck-Account": account}});
            }""")

            home(david)
            open_public(david)
            david.locator(".ligne", has_text="par bob").filter(has_text="Bob's session").locator("text=Dupliquer").click()
            assert david.input_value("#ti") == "Bob's session (copie)"
            assert david.locator("text=Séance privée").count() == 1, "The copy is private"
            david.fill("#ti", "David's version")
            sent(david)
            rows = home(bob)
            assert any("Bob's session" in t for t in rows) and not any("David's version" in t for t in rows)
            home(david)
            david.context.set_offline(True)
            david.reload()
            david.wait_for_selector("#accueil")
            open_public(david)
            assert david.locator("text=par bob").count() == 2, "Public sessions stay available offline"
            david.context.set_offline(False)

            # The administrator hides it, and its creator is told
            home(david)
            open_public(david)
            david.click("text=Bob's session")
            david.click("text=Masquer pour les autres")
            david.click("button:text-is('Sûr ?')")
            david.wait_for_selector("text=masquée")
            _, visitor = phone()
            home(visitor)
            open_public(visitor)
            assert visitor.locator("text=par bob").count() == 1, "Only the other session is left"
            home(bob)
            edit_row(bob.locator(".ligne", has_text="Bob's session"))
            bob.wait_for_selector("text=Masquée : les autres ne la voient plus.")
            home(bob)
            david.click(".ligne >> text=Bob's session")
            david.click("text=Afficher de nouveau")
            david.wait_for_selector("#choixbib")

            # Templates: only the administrator offers them to everyone, and anyone can use them
            home(bob)
            edit_row(bob.locator(".ligne", has_text="Bob's session"))
            action(bob, "Enregistrer comme modèle")
            assert bob.locator("text=Mettre dans les communs").count() == 0
            bob.fill("#ti", "Bob's template")
            sent(bob)
            home(david)
            open_templates(david)
            assert david.locator("text=Bob's template").count() == 0
            david.click("text=Demi-tours et hypercapnie")
            david.click("text=Masquer pour tous")
            david.click("button:text-is('Sûr ?')")
            david.wait_for_selector("text=masqué")
            # A new one, from the library: with the introduction, and not a session
            before = david.evaluate("JSON.parse(localStorage.getItem('bassin-2')).seances.length")
            david.click("text=+ Nouvelle séance modèle")
            david.click("button:text-is('Apnée statique')")
            david.wait_for_selector("text=Modifier le modèle")
            david.fill("#ti", "From the library")
            new = david.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            assert len(new["seances"]) == before and new["modeles"][-1]["titre"] == "From the library" and new["modeles"][-1]["disc"] == "statique"
            assert any("hyperventilation" in line for line in new["modeles"][-1]["ex"][0]["lignes"])
            if os.environ.get("SHOTS"):
                david.screenshot(path=f"{os.environ['SHOTS']}/template.png", full_page=True)
            step_back(david)
            david.wait_for_selector("button:has-text('From the library')")
            if os.environ.get("SHOTS"):
                david.screenshot(path=f"{os.environ['SHOTS']}/templates.png", full_page=True)
            david.click("text=Relaxation et statique")
            david.click("text=Copier dans les miens")
            david.fill("#ti", "David's template")
            david.click("text=Mettre dans les communs")
            david.click("text=Visible par tous, sûr ?")
            david.wait_for_selector("text=déplacé dans « Communs »")
            home(david)
            open_library(david)
            david.click("text=Canards")
            david.click("text=Copier dans les miens")
            # What is typed must be saved first, and it does not disappear
            david.fill("#nm", "David's exercise")
            david.select_option("#po", "statique")
            david.click("text=Mettre dans les communs")
            david.click("text=Visible par tous, sûr ?")
            david.wait_for_selector("text=Enregistrez d'abord vos changements.")
            david.click("button:text-is('Enregistrer')")
            section = lambda: david.evaluate("""() => { let t = ""; for (const x of document.querySelectorAll("#app h2, #app button")) { if (x.tagName === "H2") t = x.textContent; else if (x.textContent.includes("David's exercise")) return t } }""")
            assert section() == "Les miens"
            for again in (False, True):
                david.click("text=David's exercise")
                david.click("text=Mettre dans les communs")
                david.click("text=Visible par tous, sûr ?")
                david.wait_for_selector("text=déplacé dans « Communs »")
                assert section() == "Communs"
                assert david.locator("button:has-text(\"David's exercise\") >> text=ajouté aux communs").count() == 1
                if again:
                    break
                david.click("text=David's exercise")
                david.click("text=Retirer des communs")
                david.click("button:text-is('Sûr ?')")
                david.wait_for_selector("text=Remis dans « Les miens »")
                assert section() == "Les miens"
                # Not deleted by what the server tells the phone afterwards
                sent(david)
                home(david)
                open_library(david)
                assert section() == "Les miens"
            if os.environ.get("SHOTS"):
                david.screenshot(path=f"{os.environ['SHOTS']}/common-list.png", full_page=True)
            context, visitor = phone()
            home(visitor)
            context.set_offline(True)
            visitor.wait_for_timeout(500)
            open_templates(visitor)
            assert visitor.locator("text=Demi-tours et hypercapnie").count() == 0, "Hidden by the administrator"
            assert visitor.locator("text=Bob's template").count() == 0
            visitor.click("text=David's template")
            assert visitor.locator("text=Masquer pour tous").count() == 0
            visitor.click("text=Créer une séance")
            assert visitor.input_value("#ti") == "David's template"
            visitor.click("text=+ Exercice type")
            visitor.click(".trois >> text=Statique")
            visitor.click("text=David's exercise")
            assert "commun" not in visitor.evaluate("localStorage.getItem('bassin-2')")

            # A slow answer, and another account signed in on the phone: nothing is sent to it
            david_cookies, bob_cookies = david.context.cookies(), bob.context.cookies()
            context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block")
            context.add_cookies(david_cookies)
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            home(page)
            page.add_init_script(SLOW)
            context.add_cookies(bob_cookies)
            page.goto(url)
            edit_row(page.locator(".ligne", has_text="David's version"))
            page.fill("#ti", "Edited by David")
            page.wait_for_timeout(4000)
            assert not any("Edited by David" in t for t in home(bob))
            assert "Edited by David" in page.evaluate("localStorage.getItem('bassin-2')"), "Kept on the phone"
            context.add_cookies(david_cookies)
            page.goto(url)
            edit_row(page.locator(".ligne", has_text="Edited by David"))
            sent(page)
            assert any("Edited by David" in t for t in home(david))
            context.close()

            # Signing out removes the sessions from the phone
            home(bob)
            open_account(bob, "bob")
            bob.click("button:text-is('Se déconnecter')")
            bob.wait_for_selector("text=Sans compte, tout reste sur ce téléphone.")
            home(bob)
            assert bob.locator(".ligne", has_text="Bob's session").locator("text=Modifier").count() == 0
            open_public(bob)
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


def mails():
    url = "http://localhost:8767"
    with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as keys, sync_playwright() as p:
        mail = FakeSmtp(keys)
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8767", **mail.settings(url)}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone(locale="fr-FR"):
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale=locale).new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            def shot(page, name):
                assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
                if os.environ.get("SHOTS"):
                    page.screenshot(path=f"{os.environ['SHOTS']}/{name}.png", full_page=True)

            def follow(page):
                """Open the link of the next e-mail, like a tap in the mail app."""
                recipient, subject, text = mail.next()
                page.goto("about:blank")
                page.goto(re.search(r"^http\S+$", text, re.M)[0])
                return recipient, subject

            # The administrator chooses a password, then adds an address
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env,
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            david = phone()
            david.goto(f"{url}/#code={code}")
            david.fill("#mdp-password", "david's password")
            david.click("text=Enregistrer")
            open_admin(david, "Gérer les comptes")
            david.click("text=Envoyer un e-mail d'essai")
            david.wait_for_selector("text=Ajoutez et confirmez d'abord votre adresse")
            step_back(david)
            open_account(david, "david")
            david.fill("#mel", "david@example.org")
            david.fill("#mdp-mail", "david's password")
            david.click("#adresse button[type=submit]")
            david.wait_for_selector("text=ouvrez le lien envoyé à david@example.org")
            shot(david, "address")
            assert "example.org" not in david.evaluate("JSON.stringify(localStorage)"), "Not kept on the phone"
            assert follow(david)[1] == "Confirmez votre adresse pour Apnea Deck"
            david.click("text=Confirmer mon adresse")
            david.wait_for_selector("text=Adresse confirmée.")

            # Someone registers in English and confirms their address in another browser
            bob = phone("en-GB")
            ready(bob, url)
            bob.click("text=Create an account")
            bob.fill("#nom", "bob")
            bob.fill("#mdp-password", "bob's password")
            bob.fill("#mdp-encore", "bob's password")
            bob.fill("#mel", "bob@example.org")
            for wrong in ("", "bob@exmaple.org"):
                bob.fill("#mel-encore", wrong)
                bob.click("button[type=submit]")
                bob.wait_for_selector("text=The two e-mail addresses are different.")
                assert bob.evaluate("document.activeElement.id") == "mel-encore"
            bob.fill("#mel-encore", "Bob@example.org")
            assert bob.is_visible("text=Used to tell you when your account is activated")
            shot(bob, "register")
            bob.click("button[type=submit]")
            bob.wait_for_selector("text=open the link sent to bob@example.org")
            elsewhere = phone("en-GB")
            assert follow(elsewhere) == ("bob@example.org", "Your Apnea Deck account has been created")
            elsewhere.click("text=Confirm my address")
            elsewhere.wait_for_selector("text=Address confirmed.")
            assert mail.next()[:2] == ("david@example.org", "Un compte Apnea Deck attend votre activation")

            # The administrator activates one with an address and one without, and invites a third person
            phone_without = phone()
            ready(phone_without, url)
            phone_without.click("text=Créer un compte")
            phone_without.fill("#nom", "eve")
            phone_without.fill("#mdp-password", "eve's password")
            phone_without.fill("#mdp-encore", "eve's password")
            phone_without.click("button[type=submit]")
            phone_without.wait_for_selector("text=Compte créé.")
            mail.next()
            ready(david, url)
            open_admin(david, "Gérer les comptes")
            david.locator(".carte", has_text="eve").locator("text=Activer").click()
            david.wait_for_selector("text=prévenez la personne vous-même")
            david.locator(".carte", has_text="bob@example.org").locator("text=Activer").click()
            assert mail.next()[:2] == ("bob@example.org", "Your Apnea Deck account is active")
            david.wait_for_selector(".carte:has-text('bob') >> text=Lien de mot de passe")
            david.fill("#nom", "carol")
            david.fill("#mel", "carol@example.org")
            david.click("text=Créer un compte et son lien")
            david.wait_for_selector("text=Lien envoyé à carol@example.org.")
            david.wait_for_selector("text=carol@example.org · Non confirmée")
            assert mail.next()[0] == "carol@example.org"
            david.click("text=Envoyer un e-mail d'essai")
            david.wait_for_selector("text=E-mail d'essai envoyé à david@example.org.")
            assert mail.next()[1] == "Essai d'envoi d'Apnea Deck"
            shot(david, "manage")

            # Bob gives a name and agrees to messages. Nothing of it stays on the phone
            ready(bob, url)
            bob.click("text=Sign in")
            bob.fill("#nom", "bob")
            bob.fill("#mdp-password", "bob's password")
            bob.click("button[type=submit]")
            bob.wait_for_selector("text=Without an account", state="detached")
            open_account(bob, "bob")
            bob.fill("#first", "Zoé")
            bob.fill("#last", "Exemple")
            bob.click("#noms button")
            bob.wait_for_selector("#noms >> text=Saved.")
            shot(bob, "names")
            assert bob.input_value("#mel") == "bob@example.org", "Ready to be changed"
            assert not bob.is_checked("text=Receive messages from the administrator")
            bob.click("text=Receive messages from the administrator")
            bob.wait_for_selector("#adresse >> text=Saved.")
            shot(bob, "messages-choice")
            assert "Exemple" not in bob.evaluate("JSON.stringify(localStorage)")

            # The administrator writes to those who agreed
            step_back(david)
            david.click("text=Gérer les comptes")
            david.fill("#cherche-compte", "zoe exem")
            assert david.locator(".carte h3").all_inner_texts() == ["bob"], "Accents and capitals do not matter"
            david.fill("#cherche-compte", "")
            david.select_option("#etat-compte", "attente")
            david.wait_for_selector("text=Aucun compte trouvé.")
            david.select_option("#etat-compte", "")
            assert david.locator(".carte h3").all_inner_texts() == ["bob", "carol", "david", "eve"]
            shot(david, "manage-list")
            david.set_viewport_size({"width": 320, "height": 640})
            assert david.evaluate("document.documentElement.scrollWidth") <= 320, "No sideways scrolling on a narrow phone"
            david.set_viewport_size({"width": 384, "height": 800})
            david.click("text=Écrire un message")
            david.click("button:text-is('Envoyer')")
            david.wait_for_selector("text=Choisissez au moins une personne")
            assert david.locator("label.coche").count() == 1, "Only Bob agreed"
            david.click("label.coche")
            david.fill("#objet", "Piscine fermée")
            david.fill("#message", "Pas de séance mardi.")
            step_back(david)
            david.click("text=Écrire un message")
            assert david.input_value("#objet") == "Piscine fermée", "An unfinished message is kept"
            shot(david, "write")
            david.click("button:text-is('Envoyer')")
            david.click("text=Envoyer à 1 personne, sûr ?")
            david.wait_for_selector("text=1 envoyés, 0 en échec.")
            recipient, subject, text = mail.next()
            assert (recipient, subject) == ("bob@example.org", "Piscine fermée") and "You receive this message" in text
            assert "Piscine" not in david.evaluate("JSON.stringify(localStorage)")
            step_back(david)

            # Another administrator
            row = david.locator(".carte", has_text="bob@example.org")
            row.locator("text=Nommer administrateur").click()
            david.fill("#mdp-current", "wrong password")
            david.click("button[type=submit]")
            david.wait_for_selector("text=Mot de passe incorrect.")
            shot(david, "name-administrator")
            david.fill("#mdp-current", "david's password")
            david.click("button[type=submit]")
            david.wait_for_selector(".carte:has-text('bob') >> text=Administrateur")
            ready(bob, url)
            open_admin(bob, "Manage accounts")
            bob.wait_for_selector(".carte:has-text('david') >> text=Remove administrator rights")
            assert bob.locator(".carte", has_text="bob@example.org").locator("button").count() == 0, "Nothing on oneself"
            row.locator("text=Retirer les droits").click()
            david.click("text=Droits retirés, sûr ?")
            david.wait_for_selector(".carte:has-text('bob') >> text=Nommer administrateur")
            row.locator("text=Désactiver").click()
            david.wait_for_selector("text=Ses séances publiques seront cachées")

            # Forgotten password, then the address is deleted
            bob = phone("en-GB")
            ready(bob, url)
            bob.click("text=Sign in")
            bob.click("text=Forgotten password?")
            bob.fill("#nom", "bob")
            bob.click("text=Get a link")
            bob.wait_for_selector("text=a link has just been sent")
            shot(bob, "forgotten")
            assert follow(bob)[1] == "Choose a new Apnea Deck password"
            bob.fill("#mdp-password", "bob's new password")
            bob.click("text=Save")
            open_account(bob, "bob")
            bob.wait_for_selector(".mel:text-is('bob@example.org')")
            bob.click("text=Delete my address")
            bob.click("button:text-is('Sure?')")
            bob.wait_for_selector("text=Address deleted.")

            # A broken mail server is reported, and links can still be copied
            mail.secret = "changed"
            david.click("text=Envoyer un e-mail d'essai")
            david.wait_for_selector("text=L'envoi a échoué.")
            step_back(david)
            david.click("text=Gérer les comptes")
            david.wait_for_selector("text=Le dernier e-mail n'est pas parti.")
            david.locator(".carte", has_text="bob").locator("text=Lien de mot de passe").click()
            assert "/#code=" in david.input_value("#tx")

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def identity_provider():
    url = "http://localhost:8768"
    with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as keys, sync_playwright() as p:
        provider = FakeProvider(keys)
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8768", **provider.settings(url)}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone(locale="fr-FR"):
                context = browser.new_context(viewport={"width": 384, "height": 800}, locale=locale, ignore_https_errors=True)
                context.set_default_timeout(15000)
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            def shot(page, name):
                assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
                if os.environ.get("SHOTS"):
                    page.screenshot(path=f"{os.environ['SHOTS']}/{name}.png", full_page=True)

            def manage(page):
                ready(page, url)
                open_admin(page, "Gérer les comptes")

            # The administrator signs in with a password, then links the account
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env,
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            david = phone()
            david.goto(f"{url}/#code={code}")
            david.fill("#mdp-password", "david's password")
            david.click("text=Enregistrer")
            open_account(david, "david")
            shot(david, "account")
            david.click("text=Relier à Authentik")
            david.fill("#mdp-current", "wrong password")
            david.click("button[type=submit]")
            david.wait_for_selector("text=Identifiant ou mot de passe incorrect.")
            david.fill("#mdp-current", "david's password")
            shot(david, "link")
            david.click("button[type=submit]")
            david.wait_for_selector("text=Compte relié à Authentik.")
            assert "oidc" not in david.url
            shot(david, "linked")

            # Someone new, in English. A name that is taken does not lose the sign-in
            provider.person = "person-2"
            bob = phone("en-GB")
            ready(bob, url)
            bob.click("text=Sign in")
            shot(bob, "sign-in")
            bob.click("text=Continue with Authentik")
            bob.wait_for_selector("text=First sign-in with Authentik. Choose the nickname for your account.")
            shot(bob, "nickname")
            assert "3 to 30 characters" not in bob.inner_text("body")
            bob.fill("#nom", "b")
            bob.click("button[type=submit]")
            bob.wait_for_selector("text=Choose a nickname, not your full name: 3 to 30 characters")
            bob.fill("#nom", "david")
            bob.click("button[type=submit]")
            bob.wait_for_selector("text=This username is taken.")
            bob.fill("#nom", "bob")
            bob.click("button[type=submit]")
            bob.wait_for_selector("text=Account created. You can sign in once")

            def bob_signs_in():
                ready(bob, url)
                bob.click("button:text-is('Sign in')")
                bob.click("text=Continue with Authentik")

            bob_signs_in()
            bob.wait_for_selector("text=This account is waiting for the administrator to activate it.")
            manage(david)
            david.locator(".carte", has_text="bob").locator("text=Activer").click()
            david.wait_for_selector(".carte:has-text('bob') >> text=Désactiver")
            shot(david, "manage")
            bob_signs_in()
            open_account(bob, "bob")
            assert bob.locator("text=Change the password").count() == 0, "There is none to change"
            bob.click("text=Unlink from Authentik")
            bob.wait_for_selector("text=Ask the administrator for a password link first")
            shot(bob, "no-password")

            # Signed in, the phone works without a network and without the provider
            bob.context.set_offline(True)
            step_back(bob)
            new_session(bob)
            bob.locator("button", has_text="tatic").first.click()
            bob.click("text=Empty session")
            bob.fill("#ti", "Offline")
            bob.wait_for_timeout(300)
            bob.context.set_offline(False)
            ready(bob, url)
            sent(bob)

            # Deactivated: signed out, but the phone keeps its sessions
            david.click("text=Désactiver")
            david.click("text=Désactiver ce compte, sûr ?")
            david.wait_for_selector(".carte:has-text('bob') >> text=Désactivé")
            assert david.locator("text=Refuser").count() == 0, "It would delete the account"
            shot(david, "deactivated")
            bob_signs_in()
            bob.wait_for_selector("text=This account is deactivated. Contact the administrator.")
            ready(bob, url)
            assert any("Offline" in t for t in bob.locator(".ligne").all_inner_texts())
            david.click("text=Réactiver")
            david.wait_for_selector(".carte:has-text('bob') >> text=Désactiver")
            bob_signs_in()
            signed_in(bob, "bob")

            # The person gives up at the provider, then the administrator removes the link
            provider.person = None
            visitor = phone()
            ready(visitor, url)
            visitor.click("text=Se connecter")
            visitor.click("text=Continuer avec Authentik")
            visitor.wait_for_selector("text=La connexion avec Authentik n'a pas abouti. Réessayez, ou utilisez votre mot de passe.")
            step_back(david)
            open_account(david, "david")
            david.click("text=Ne plus relier à Authentik")
            david.click("button:text-is('Sûr ?')")
            david.wait_for_selector("button:text-is('Relier à Authentik')")

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def estimates():
    url = "http://localhost:8769"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8769"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            stored = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")

            # Estimated duration of the exercises
            context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block")
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api**", lambda route: route.abort())
            page.goto(url)
            source = """# Estimates | 12:00-13:00, dynamique, 8 participants, 1 ligne d'eau, 25 m en 0:25, encadrant : Test
## Sign | 9
> 1 x 50 m
## Gap | 6
> 1 x 50 m écart 0:30
## Close | 5
> 1 x 50 m écart 0:10
## Breaths | 30
> 8 x 25 m inspirations 6 5 4 3 4 5 6
## Tight | 13
> 4 x 50 m départ 3:00
## Odd | 5
> 1 x 35 m
## Static | 5
> 4 x 1:00 récup 0:30
## Buddies | 9
> 2 x 1:00 récup 0:30 binômes
## Still | 5
> 3 x 1:00 inspirations 6 4
## Free | 5
> libre"""
            paste_page(page)
            page.fill("#imp", source)
            page.click("button:text-is('Ajouter')")
            session = lambda: stored(page)["seances"][-1]
            card = lambda name: page.locator(".carte", has=page.locator(f".ouvre:text-is('{name}')"))
            def estimate(name):
                found = re.search(r"Durée estimée : (\S+)", card(name).inner_text())
                return found and found[1]
            STATIC = {"Static": "5:30", "Buddies": "5:30", "Still": "3:50", "Free": None}
            def exercise(name):
                """The total, minus the setup time shown next to it"""
                found = re.search(r"Durée estimée : (\d+):(\d+)\s+Exercice (\d+):(\d+), mise en place (\d+):00", card(name).inner_text())
                if not found:
                    return estimate(name)
                a, b, c, d, setup = map(int, found.groups())
                assert a == c + setup and b == d, found[0]
                return f"{c}:{d:02}"
            def check(**expected):
                found = {name: exercise(name) for name in {**expected, **STATIC}}
                assert found == {**expected, **STATIC}, found
            assert (session()["nageurs"], session()["enc"], session()["note"]) == (8, "Test", ""), session()
            assert "couloirs" not in session() and "t25" not in session(), "Default values are not stored"
            check(Sign="8:22", Gap="4:24", Close="2:04", Tight="33:58", Odd="6:22")
            assert "Le groupe n'a pas le temps de passer dans l'intervalle prévu." in card("Tight").inner_text()
            assert "Plus long que la durée prévue." in card("Tight").inner_text()
            assert "Plus long" not in card("Sign").inner_text() and card("Sign").locator("text=Utiliser cette durée").count() == 0
            field(page, "#np").fill("4")
            check(Breaths="18:30")
            field(page, "#np").fill("2")
            check(Tight="10:58")
            assert "alerte" not in card("Tight").inner_html()
            field(page, "#np").fill("1")
            check(Sign="0:54", Breaths="6:05")
            field(page, "#nl").fill("4")
            check(Sign="0:54")
            field(page, "#np").fill("8")
            field(page, "#nl").fill("2")
            check(Sign="4:06")
            field(page, "#nl").fill("0")
            assert "couloirs" not in session()
            field(page, "#nl").fill("2")
            field(page, "#t25").fill("0:30")
            check(Sign="4:46")
            action(page, "Copier le texte")
            text = page.input_value("#tx")
            assert text == source.replace("1 ligne ", "2 lignes ").replace("en 0:25", "en 0:30"), text
            step_back(page)
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + "/estimate-session.png", full_page=True)
            field(page, "#pr").fill("0")
            assert session()["prep"] == 0 and estimate("Static") == "5:30"
            field(page, "#pr").fill("")
            assert "prep" not in session() and estimate("Static") == "7:30", "2 minutes by default"
            page.select_option("#di", "statique")
            assert page.locator("#pr").count() == 1
            page.select_option("#di", "dynamique")
            card("Gap").locator("text=Utiliser cette durée").click()
            assert session()["ex"][1]["min"] == 3, "2 min 34, rounded up: the setup is not part of it"
            action(page, "Dupliquer")
            assert session()["nageurs"] == 8
            field(page, "#np").fill("")
            check(Sign=None, Gap=None)
            assert "nageurs" not in session()

            # In the form
            form = lambda: page.inner_text("#app")
            edit = lambda name: card(name).locator(".ouvre").click()
            edit("Sign")
            assert "Indiquez le nombre de participants" in form() and "Durée estimée" not in form()
            step_back(page)
            field(page, "#np").fill("16")
            edit("Sign")
            assert page.input_value("#su") == "ok" and "Durée estimée : 9:42" in form(), form()
            page.select_option("#su", "ecart")
            assert "Durée estimée : 4:34" in form(), form()
            page.click("[aria-label='Ajouter 5 secondes : Avec un écart de']")
            assert "Durée estimée : 5:09" in form()
            page.fill("[aria-label='Avec un écart de'] input", "x")
            assert "Durée estimée" not in form()
            page.click("button:text-is('Enregistrer')")
            assert "Avec un écart de : écrivez le temps comme 1:30." in form()
            page.fill("[aria-label='Avec un écart de'] input", "0:35")
            page.fill("#mi", "2")
            assert "Plus long que la durée prévue." in form() and "jamais un signal de départ" in form()
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + "/estimate-form.png", full_page=True)
            page.click("text=Utiliser cette durée")
            assert page.input_value("#mi") == "6" and "Plus long" not in form()
            assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
            page.click("button:text-is('Enregistrer')")
            assert session()["ex"][0]["ch"] == {"t": "distances", "n": 1, "dists": [50], "inter": [], "ecart": 35}
            assert session()["ex"][0]["min"] == 6
            edit("Sign")
            page.select_option("#su", "ok")
            page.click("button:text-is('Enregistrer')")
            assert "ecart" not in session()["ex"][0]["ch"]
            edit("Static")
            assert "Durée estimée : 7:30" in form() and "participants" not in form()
            page.select_option("#ty", "libre")
            assert "Durée estimée" not in form()
            step_back(page)

            # The safety reminder follows the start rule, and the timer never shows the estimate
            show_print(page)
            assert "1 x 50 m, 30 s d'écart entre nageurs" in page.inner_text("#fiche")
            step_back(page)
            action(page, "Enregistrer comme modèle")
            assert not {"nageurs", "couloirs", "t25"} & set(stored(page)["modeles"][-1]) and page.locator("#np").count() == 0
            step_back(page)
            step_back(page)
            page.locator(".ligne > button", has_text="Estimates").first.click()
            page.click("text=Démarrer la séance")
            sign, gap = "Ne partir qu'après le signe OK du précédent, même si le chrono sonne.", "Sécurité par le précédent, 30 s d'écart entre nageurs."
            assert sign in form() and "Sécurité par" not in form() and "Durée estimée" not in form()
            page.click("text=Étape suivante")
            assert gap in form() and "signe OK" not in form() and "Durée estimée" not in form()
            page.click("text=Fin")
            page.click("text=Sûr ?")
            page.click("text=Terminer sans bilan")
            page.click("button:text-is('Confirmer')")
            choose(page, "#langue", "en")
            paste_page(page)
            for bad in ("1 x 50 m gap 0:00", "1 x 50 m gap abc", "2 x 1:00 recovery 1:00 gap 0:30", "4 starts 3:00 gap 0:30"):
                page.fill("#imp", f"# Bad | 20:00-21:00\n## Step | 5\n> {bad}")
                page.click("button:text-is('Add')")
                assert "Timer not understood" in page.inner_text("#app"), bad
            english = "# English | 20:00-21:00, dynamic, 6 participants, 2 lanes, 25 m in 0:30, setup 3 min, a note\n## Gap | 9\n> 2 x 50 m starts 2:00 gap 0:30\n## Counted | 9\n> 3 x 25 m breaths 6 1 gap 0:10"
            page.fill("#imp", english)
            page.click("button:text-is('Add')")
            assert (session()["note"], session()["nageurs"], session()["couloirs"], session()["t25"], session()["prep"]) == ("a note", 6, 2, 30, 3)
            assert "Estimated duration: 4:04" in page.inner_text("#app"), page.inner_text("#app")
            action(page, "Copy the text")
            assert page.input_value("#tx") == english
            step_back(page)
            page.click("text=+ Saved exercise")
            page.click("button:has-text('8 x 25 m, counted breaths')")
            assert session()["ex"][-1]["ch"] == {"t": "distances", "n": 8, "dists": [25], "insp": [6, 5, 4, 3, 4, 5, 6], "ecart": 10}
            view(page)
            page.click("text=Start the session")
            assert "Safety by the previous diver, 30 s between divers." in page.inner_text("#app")
            context.close()

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def levels():
    """Goals of the supervised levels: values, places where they appear, administrator, old and unknown data."""
    url = "http://localhost:8770"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8770"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            stored = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            text = lambda page: page.inner_text("#app")
            safety = "Objectifs de fin de formation, pas un programme du jour. Jamais d'hyperventilation, jamais sans surveillance."
            safety_en = "End-of-course goals, not today's programme. Never hyperventilate, never without supervision."

            def shot(page, name, **options):
                if os.environ.get("SHOTS"):
                    page.screenshot(path=f"{os.environ['SHOTS']}/{name}.png", **options)

            def phone(**options):
                context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", timezone_id="Europe/Paris", **options)
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            # Without accounts: the provided values, nothing to edit
            page = phone()
            ready(page, url)
            assert "Objectifs par niveau" not in text(page)
            paste_page(page)
            page.fill("#imp", "# Levels | 12:00-13:00, dynamique, niveaux tous\n## Step | 5\n> 2 x 1:00 récup 0:30")
            page.click("button:text-is('Ajouter')")
            session = lambda: stored(page)["seances"][-1]
            assert session()["note"] == "niveaux tous" and "niv" not in session(), session()
            assert page.locator(".niv input").count() == 5 and page.locator(".niv input:checked").count() == 0
            assert safety not in text(page)
            show_print(page)
            assert safety not in page.inner_text("#fiche")
            step_back(page)
            for code, goals in {
                "AEL": ["Distance : 25 m", "Statique : 1:30", "Profondeur : 10 m"],
                "AP": ["Distance : 50 m", "Série : 4 x 25 m, départ toutes les 1:15", "Statique : 2:00"],
                "ACEL": ["Distance : 50 m", "Série : 4 x 25 m, départ toutes les 1:15", "Statique : 2:30", "Profondeur : 20 m"],
                "AC": ["Distance : 75 m", "Série : 4 x 50 m, départ toutes les 2:00", "Statique : 3:00"],
                "IE": ["Série : 3 x 50 m, départ toutes les 1:45", "Statique 1:00, puis 25 m sans reprendre d'air en 30 s",
                       "Autres épreuves : 400 m palmes, mannequin, sauvetage"],
            }.items():
                box = field(page, f".niv label:text-is('{code}')")
                box.click()
                assert session()["niv"] == [code]
                assert page.locator(".buts li").all_inner_texts() == goals, page.locator(".buts li").all_inner_texts()
                assert page.locator(".buts .avis").inner_text() == safety
                box.click()
                assert "niv" not in session() and page.locator(".buts").count() == 0
            field(page, ".niv label:text-is('IE')").click()
            field(page, ".niv label:text-is('AP')").click()
            assert page.locator(".buts h3").all_inner_texts() == ["Objectifs AP", "Objectifs IE"]
            assert page.locator(".buts .avis").count() == 1
            # On the page of the session, the safety page is between the goals and the schedule
            page.click("text=Voir la séance")
            assert page.evaluate("document.querySelector('.buts').nextElementSibling.innerText") == "Page sécurité"
            assert page.evaluate("document.querySelector('#horaire').previousElementSibling.innerText") == "Page sécurité"
            page.click("#actions >> text=Modifier")
            assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
            shot(page, "levels-session", full_page=True)

            # Printed sheet, Word file, text, template, copy
            show_print(page)
            # A dynamic session: distance, series and other tests, not static nor depth
            content = page.inner_text("#fiche")
            assert "Distance : 50 m" in content and "Autres épreuves" in content and safety in content
            assert "Statique" not in content and "Profondeur" not in content
            pdf = page.pdf(prefer_css_page_size=True)
            assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == 2, "The sheet still has two pages"
            if os.environ.get("SHOTS"):
                Path(os.environ["SHOTS"], "levels.pdf").write_bytes(pdf)
            with page.expect_download() as download:
                page.click("text=Télécharger en Word")
            with zipfile.ZipFile(download.value.path()) as word:
                document = word.read("word/document.xml").decode()
            ElementTree.fromstring(document)
            assert "Objectifs AP" in document and safety in document
            step_back(page)
            action(page, "Copier le texte")
            french = page.input_value("#tx")
            assert ", niveaux AP IE, niveaux tous" in french, french
            step_back(page)
            action(page, "Enregistrer comme modèle")
            assert stored(page)["modeles"][-1]["niv"] == ["IE", "AP"]
            page.click("text=Créer une séance")
            assert session()["niv"] == ["IE", "AP"]

            # The longest provided sessions still print on two pages with a level
            for kind in ("statique", "dynamique"):
                page.goto(url)
                new_session(page)
                page.click(f"text=Apnée {kind}")
                page.locator(".pile button", has_text="min d'exercices").last.click()
                field(page, ".niv label:text-is('ACEL')").click()
                show_print(page)
                pages = len(re.findall(rb"/Type\s*/Page\b", page.pdf(prefer_css_page_size=True)))
                assert pages == 2, (kind, pages)
            page.goto(url)
            page.locator(".ligne > button", has_text="Levels").last.click()
            step_back(page)
            edit_row(page.locator(".ligne", has_text="Levels").last)

            # During the session: closed at first, under the timer, which keeps running
            view(page)
            assert safety in text(page)
            page.click("text=Démarrer la séance")
            assert page.locator("#buts").is_hidden()
            page.click("#go")
            page.click("button:text-is('Objectifs')")
            assert page.locator("#buts").is_visible() and safety in page.inner_text("#buts")
            before = page.inner_text("#temps")
            until(page, "before => document.getElementById('temps').textContent !== before", before)
            assert page.inner_text("#go") == "Pause" and page.locator("button:text-is('Incident')").is_visible()
            bottom = page.locator("#buts .avis").bounding_box()
            assert bottom["y"] + bottom["height"] <= page.locator(".bas").bounding_box()["y"], "The safety text is not hidden"
            shot(page, "levels-live")
            page.click("button:text-is('Objectifs')")
            assert page.locator("#buts").is_hidden()
            page.click("text=Fin")
            page.click("text=Sûr ?")
            page.click("text=Terminer sans bilan")
            page.click("button:text-is('Confirmer')")

            # English, and a text in either language
            choose(page, "#langue", "en")
            paste_page(page)
            page.fill("#imp", french)
            page.click("button:text-is('Add')")
            assert (session()["niv"], session()["note"]) == (["AP", "IE"], "niveaux tous"), session()
            shown = page.locator(".buts li").all_text_contents()
            assert "Series: 4 x 25 m, start every 1:15" in shown and "Other tests: 400 m with fins, mannequin, rescue" in shown, shown
            assert "Static 1:00, then 25 m without taking a breath in 30 s" in shown and page.locator(".buts .avis").text_content() == safety_en
            action(page, "Copy the text")
            assert ", levels AP IE, niveaux tous" in page.input_value("#tx")
            page.context.close()

            # With accounts: the administrator changes the goals for everyone
            server.kill()
            server.wait()
            env |= {"APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
            server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env,
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            admin, visitor = phone(), phone()
            admin.goto(f"{url}/#code={code}")
            admin.fill("#mdp-password", "david's password")
            admin.click("text=Enregistrer")
            open_admin(admin, "Objectifs par niveau")
            card = lambda code: admin.locator(".carte", has=admin.locator(f"h3:text-is('{code}')"))
            assert safety in text(admin) and card("AP").locator("text=Revenir aux valeurs FFESSM").count() == 0
            card("IE").locator("text=Modifier").click()
            shot(admin, "levels-form", full_page=True)
            admin.fill("#nv-m", "")
            admin.click("button:text-is('Enregistrer')")
            assert "Série : remplissez les trois champs." in text(admin)
            admin.fill("#nv-m", "50")
            admin.fill("#nv-stat", "x")
            admin.click("button:text-is('Enregistrer')")
            assert "Statique : écrivez le temps comme 1:30." in text(admin)
            admin.fill("#nv-stat", "1:10")
            admin.click("button:text-is('Enregistrer')")
            card("IE").locator("text=Statique 1:10, puis 25 m").wait_for()
            admin.click("text=Ajouter un niveau")
            admin.fill("#nv-code", "AP")
            admin.fill("#nv-dist", "30")
            admin.click("button:text-is('Enregistrer')")
            assert "Ce niveau existe déjà." in text(admin)
            admin.fill("#nv-code", "aeel")
            admin.click("button:text-is('Enregistrer')")
            card("AEEL").wait_for()
            card("AC").locator("text=Masquer pour tous").click()
            card("AC").locator("text=Sûr ?").click()
            card("AC").locator("text=Afficher de nouveau").wait_for()
            shot(admin, "levels-admin", full_page=True)

            # A visitor sees the changes, offline too, and cannot edit
            ready(visitor, url, ("/api/templates",))
            assert "Objectifs par niveau" not in text(visitor)
            visitor.route("**/api**", lambda route: route.abort())
            paste_page(visitor)
            visitor.fill("#imp", "# Visitor | 12:00-13:00, dynamique, niveaux AC AEEL IE\n## Step | 5")
            visitor.click("button:text-is('Ajouter')")
            assert stored(visitor)["seances"][-1]["niv"] == ["AC", "AEEL", "IE"]
            field(visitor, ".niv label")
            assert visitor.locator(".niv label").all_inner_texts() == ["AEL", "AP", "ACEL", "IE", "AEEL"]
            assert visitor.locator(".buts h3").all_inner_texts() == ["Objectifs IE", "Objectifs AEEL"], "A hidden level is ignored"
            assert "Statique 1:10, puis 25 m sans reprendre d'air en 30 s" in text(visitor)

            # Provided values again, and an added level disappears
            card("IE").locator("text=Revenir aux valeurs FFESSM").click()
            card("IE").locator("text=Sûr ?").click()
            card("IE").locator("text=Statique 1:00, puis 25 m").wait_for()
            card("AEEL").locator("text=Supprimer ce niveau").click()
            card("AEEL").locator("text=Confirmer la suppression").click()
            card("AEEL").wait_for(state="detached")
            card("AC").locator("text=Afficher de nouveau").click()
            card("AC").locator("text=Masquer pour tous").wait_for()

            # A public session shows its goals
            step_back(admin)
            paste_page(admin)
            admin.fill("#imp", "# Shared | 12:00-13:00, dynamique, niveaux ACEL\n## Step | 5")
            admin.click("button:text-is('Ajouter')")
            admin.click("text=Rendre publique")
            admin.click("text=Visible par tous, sûr ?")
            sent(admin)
            visitor.unroute("**/api**")
            ready(visitor, url, ("/api/public", "/api/templates"))
            open_public(visitor)
            visitor.locator(".ligne > button", has_text="Shared").click()
            assert "Objectifs ACEL" in text(visitor) and "Profondeur : 20 m" in text(visitor) and safety in text(visitor)

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def goals_text():
    """Text under the goals: changed or emptied in a session, default one set by the administrator, and where it is used."""
    url = "http://localhost:8794"
    provided = "Objectifs de fin de formation, pas un programme du jour. Jamais d'hyperventilation, jamais sans surveillance."
    provided_en = "End-of-course goals, not today's programme. Never hyperventilate, never without supervision."
    always, alert = "Jamais d'hyperventilation, jamais d'apnée sans surveillance.", "Alerte : poste de secours, 15 ou 112"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8794", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env,
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone():
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block").new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.set_default_timeout(8000)
                return page

            def shot(page, name):
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"{name}.png"), full_page=True)

            db = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            under = lambda page: page.locator(".buts .avis").all_text_contents()  # Folded on the edit page
            session = lambda name: next(s for s in db(admin)["seances"] if s["titre"] == name)

            def edit(name):
                admin.goto(url)
                edit_row(admin.locator(".ligne", has=admin.locator("button", has_text=re.compile(rf"^{name}(?! \()"))).first)

            def sheet(page, expected):
                """The same text when printing, in the PDF and in the Word file. The safety page keeps its two lines."""
                show_print(page)
                texts = pdf_pages(download(page, "Télécharger en PDF").path())
                with zipfile.ZipFile(download(page, "Télécharger en Word").path()) as word:
                    document = word.read("word/document.xml").decode()
                ElementTree.fromstring(document)
                cells = page.locator("#fiche .bu td.r").all_inner_texts()
                assert cells == ([expected] if expected else []), cells
                flat = " ".join(texts).replace("\n", " ")
                for content in (flat, document, page.inner_text("#fiche")):
                    assert always in content and alert in content and "Distance : 50 m" in content
                    assert not expected or expected in content, (expected, content)
                    assert expected == provided or provided not in content
                assert len(texts) == 2 and len(re.findall(rb"/Type\s*/Page\b", page.pdf(prefer_css_page_size=True))) == 2
                step_back(page)

            admin = phone()
            admin.goto(f"{url}/#code={code}")
            admin.fill("#mdp-password", "david's password")
            admin.click("text=Enregistrer")
            open_admin(admin, "Objectifs par niveau")
            step_back(admin)
            for name in ("Old", "Mine", "Empty"):
                paste(admin, f"# {name} | 20:00-21:00, dynamique, niveaux AP\n## Step | 5")
                step_back(admin)

            # Never changed: the text of before, and nothing stored. No level, no text and no button
            edit("Old")
            assert under(admin) == [provided] and "avis" not in session("Old")
            sheet(admin, provided)
            field(admin, ".niv label:text-is('AP')").click()
            assert admin.locator("text=Modifier ce texte").count() == 0 and under(admin) == []
            field(admin, ".niv label:text-is('AP')").click()

            # Changed in one session
            edit("Mine")
            shot(admin, "goals-text-session")
            field(admin, "text=Modifier ce texte").click()
            assert admin.input_value("#av") == provided
            assert "Ce texte contient une consigne de sécurité." in admin.inner_text(".page .alerte")
            shot(admin, "goals-text-form")
            admin.fill("#av", "  Viser la technique.\nJamais seul. ")
            mine = "Viser la technique. Jamais seul."
            assert session("Mine")["avis"] == mine and "avis" not in session("Old")
            step_back(admin)
            assert under(admin) == [mine]
            sheet(admin, mine)

            # Kept in a copy, a template, a session made from it, and during the session
            action(admin, "Dupliquer")
            assert session("Mine (copie)")["avis"] == mine
            action(admin, "Enregistrer comme modèle")
            assert db(admin)["modeles"][-1]["avis"] == mine and admin.locator("text=Modifier ce texte").count() == 1
            admin.click("button:text-is('Créer une séance')")
            assert db(admin)["seances"][-1]["avis"] == mine
            view(admin)
            assert under(admin) == [mine] and admin.locator("text=Modifier ce texte").count() == 0
            admin.click("text=Démarrer la séance")
            assert db(admin)["cours"]["avis"] == mine
            admin.click("button:text-is('Objectifs')")
            assert under(admin) == [mine]
            admin.click("text=Fin")
            admin.click("text=Sûr ?")
            admin.click("text=Terminer sans bilan")
            admin.click("button:text-is('Confirmer')")

            # The longest text, with every level, and a character that the PDF cannot show
            edit("Mine")
            field(admin, "text=Modifier ce texte").click()
            admin.fill("#av", "Jamais seul 🐟")
            step_back(admin)
            show_print(admin)
            admin.click("button:text-is('Télécharger en PDF')")
            assert "🐟" in admin.inner_text(".page")
            step_back(admin)
            field(admin, "text=Modifier ce texte").click()
            admin.fill("#av", ("Objectif du jour " * 20)[:200].strip())
            step_back(admin)
            sheet(admin, ("Objectif du jour " * 20)[:200].strip())
            field(admin, "text=Modifier ce texte").click()
            admin.fill("#av", "W" * 200)
            step_back(admin)
            assert admin.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
            field(admin, "text=Modifier ce texte").click()
            admin.click("text=Revenir au texte par défaut")
            admin.click("text=Sûr ?")
            assert admin.input_value("#av") == provided and "avis" not in session("Mine")
            admin.fill("#av", mine)

            # Emptied: it stays empty, and can be written again
            edit("Empty")
            field(admin, "text=Modifier ce texte").click()
            admin.fill("#av", " ")
            step_back(admin)
            assert session("Empty")["avis"] == "" and under(admin) == []
            sheet(admin, "")
            field(admin, "text=Modifier ce texte").click()
            assert admin.input_value("#av") == ""
            step_back(admin)

            # Default text, in both languages: followed by the sessions that were not changed
            admin.goto(url)
            open_admin(admin, "Objectifs par niveau")
            card = admin.locator(".carte", has=admin.locator("h3:text-is('Texte sous les objectifs')"))
            assert provided in card.inner_text() and provided_en in card.inner_text()
            card.locator("text=Modifier").click()
            assert (admin.input_value("#av-fr"), admin.input_value("#av-en")) == (provided, provided_en)
            admin.fill("#av-fr", "Nouveau défaut. Jamais seul.")
            one_only = admin.locator("text=Un texte n'est changé que dans une langue")
            assert one_only.is_visible() and not admin.is_visible("#av-en"), "The other language keeps the old text"
            admin.select_option("#autre-langue", "en")
            admin.fill("#av-en", "")
            assert not one_only.is_visible()
            shot(admin, "goals-text-admin-form")
            admin.click("button:text-is('Enregistrer')")
            card.locator("text=Nouveau défaut. Jamais seul.").wait_for()
            shot(admin, "goals-text-admin")
            edit("Old")
            assert under(admin) == ["Nouveau défaut. Jamais seul."]
            sheet(admin, "Nouveau défaut. Jamais seul.")
            edit("Empty")
            assert under(admin) == []
            edit("Mine")
            assert under(admin) == [mine]
            admin.click("text=Rendre publique")
            admin.click("text=Visible par tous, sûr ?")
            sent(admin)

            # A visitor sees both, offline too, in English too
            visitor = phone()
            ready(visitor, url, ("/api/public", "/api/templates"))
            visitor.route("**/api**", lambda route: route.abort())
            open_public(visitor)
            visitor.locator(".ligne > button", has_text="Mine").click()
            assert under(visitor) == [mine]
            step_back(visitor)
            paste(visitor, "# Visitor | 12:00-13:00, dynamique, niveaux AP\n## Step | 5")
            assert under(visitor) == ["Nouveau défaut. Jamais seul."]
            step_back(visitor)
            choose(visitor, "#langue", "en")
            edit_row(visitor.locator(".ligne", has_text="Visitor").first)
            assert under(visitor) == [] and visitor.locator("text=Edit this text").count() == 1

            # The provided text again
            admin.goto(url)
            open_admin(admin, "Objectifs par niveau")
            card.locator("text=Modifier").click()
            admin.click("text=Revenir au texte fourni")
            admin.click("text=Sûr ?")
            card.locator(f"text={provided_en}").wait_for()
            edit("Old")
            assert under(admin) == [provided]

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def printing():
    """Printed sheet: the exercises on one page whenever the text can stay readable, then safety."""
    url = "http://localhost:8771"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8771"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def sheet(name, steps, lines, language="fr", levels="", width=384):
                """Import a session, print it, and return the number of pages, the text sizes, the place of the goals and the message."""
                context = browser.new_context(viewport={"width": width, "height": 800}, locale=language, timezone_id="Europe/Paris", service_workers="block")
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.route("**/api**", lambda route: route.abort())
                page.goto(url)
                fr = language == "fr"
                source = f"# {name} | 20:00-21:30, " + ("dynamique" if fr else "dynamic") + (f", {'niveaux' if fr else 'levels'} {levels}" if levels else "")
                for i in range(steps):
                    source += f"\n## Exercise number {i + 1} | 5\n! Safety {i + 1}" + "".join(f"\nInstruction {i + 1}.{j + 1}." for j in range(lines))
                paste_page(page)
                page.fill("#imp", source)
                page.click("button:text-is('Ajouter')" if fr else "button:text-is('Add')")
                show_print(page)
                content = page.inner_text("#fiche")
                for i in range(steps):
                    for line in [f"Safety {i + 1}"] + [f"Instruction {i + 1}.{j + 1}." for j in range(lines)]:
                        assert line in content, (name, line)
                assert ("Pas d'hyperventilation" if fr else "No hyperventilation") in page.inner_text("#fiche .p2")
                sizes = page.evaluate("[...document.querySelectorAll('#fiche .ex, #fiche .su')].map(t => Math.round(parseFloat(getComputedStyle(t).fontSize) * 1.5) / 2)")
                goals = [part for part in ("p1", "p2") if page.locator(f"#fiche .{part} .bu").count()]
                for part in goals:
                    assert ("Jamais d'hyperventilation, jamais sans surveillance." if fr else "Never hyperventilate, never without supervision.") in page.inner_text(f"#fiche .{part} .bu")
                message = page.locator("text=Les exercices ne tiennent pas sur une page." if fr else "text=The exercises do not fit on one page.").count()
                assert page.evaluate("document.querySelectorAll('#fiche').length") == 1, "The measured copy is removed"
                assert page.evaluate("document.documentElement.scrollWidth") <= width, "No sideways scrolling"
                pdf = page.pdf(prefer_css_page_size=True)
                made = download(page, "Télécharger en PDF" if fr else "Download as PDF")
                texts = pdf_pages(made.path())
                for i in range(steps):
                    for line in [f"Safety {i + 1}"] + [f"Instruction {i + 1}.{j + 1}." for j in range(lines)]:
                        assert line in "\n".join(texts[:-1]).split("\n"), (name, line)
                assert ("Pas d'hyperventilation" if fr else "No hyperventilation") in texts[-1]
                assert [text.split("\n")[-1] for text in texts] == [f"page {i + 1}/{len(texts)}" for i in range(len(texts))]
                assert bool(goals) == (("Jamais d'hyperventilation, jamais sans" if fr else "Never hyperventilate, never without") in " ".join(texts).replace("\n", " "))
                printed = len(re.findall(rb"/Type\s*/Page\b", pdf))
                assert len(texts) == printed, (name, len(texts), printed)
                file = download(page, "Télécharger en Word" if fr else "Download as Word")
                with zipfile.ZipFile(file.path()) as word:
                    document = word.read("word/document.xml").decode()
                    footer = word.read("word/footer1.xml").decode()
                ElementTree.fromstring(document)
                ElementTree.fromstring(footer)
                assert " PAGE " in footer and " NUMPAGES " in footer
                assert f'<w:sz w:val="{round(sizes[0] * 2)}"/>' in document, "Same text size in the Word file"
                if goals:
                    assert (document.index("End-of-course" if not fr else "Objectifs de fin") > document.index("w:pageBreakBefore")) == (goals == ["p2"])
                if os.environ.get("SHOTS"):
                    Path(os.environ["SHOTS"], f"print-{name}.pdf").write_bytes(pdf)
                    file.save_as(Path(os.environ["SHOTS"], f"print-{name}.docx"))
                    made.save_as(Path(os.environ["SHOTS"], f"print-{name}-app.pdf"))
                context.close()
                return len(re.findall(rb"/Type\s*/Page\b", pdf)), sizes[0], sizes[1], goals, message

            # Short: large text, two pages
            short = sheet("short", 5, 1)
            assert short == (2, 16, 15, [], 0), short
            # Longer: smaller text, still two pages, and the same on any screen
            pages, size, safety, goals, message = sheet("long", 7, 4)
            assert (pages, safety, goals, message) == (2, 15, [], 0) and 9 <= size < 16, size
            assert sheet("long-wide", 7, 4, width=1200)[1] == size
            # The goals stay on the first page as long as they fit there
            pages, with_goals, _, goals, message = sheet("goals", 7, 4, levels="AP")
            assert (pages, goals, message) == (2, ["p1"], 0) and 9 <= with_goals <= size
            # Then they move, with their safety text, to the safety page, which stays on one page
            for language in ("fr", "en"):
                pages, size, _, goals, message = sheet(f"moved-{language}", 7, 6, language, "AEL AP ACEL AC IE")
                assert (pages, goals, message) == (2, ["p2"], 0) and size >= 9, (pages, size, goals, message)
            # Too long: one more page, smallest text, a message, and nothing removed
            for language in ("fr", "en"):
                long = sheet(f"too-long-{language}", 9, 9, language)
                assert long == (3, 9, 15, [], 1), long
            assert sheet("too-long-goals", 9, 9, levels="AP")[3:] == (["p1"], 1)
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def sheet_details():
    """File names, goal of the day, goals by type of session, footer, and characters that the PDF cannot show."""
    url = "http://localhost:8786"
    safety = "Jamais d'hyperventilation, jamais sans surveillance."
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8786"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors)
            page.goto(url)
            paste(page, "# Séance statique | 20:00-21:00, statique, niveaux AP IE\n## Cœur à l'eau | 5\n! Sécurité d'abord…\nÉlan « doux » – 10 €")
            page.fill("#da", "2027-01-05")
            field(page, "#en").fill("Encadrant")
            show_print(page)
            assert page.title() == "2027-01-05-Seance-statique", page.title()
            assert "objectif du jour" not in page.inner_text("#fiche").lower()
            for part in ("p1", "p2"):
                assert "5 janvier 2027, Encadrant" in page.inner_text(f"#fiche .{part} .pied")
                assert f"page {part[1]}/2" in page.inner_text(f"#fiche .{part} .pied")
            made = download(page, "Télécharger en PDF")
            assert made.suggested_filename == "2027-01-05-Seance-statique.pdf"
            assert download(page, "Télécharger en Word").suggested_filename == "2027-01-05-Seance-statique.docx"
            texts = pdf_pages(made.path())
            assert len(texts) == 2
            for text in ("Statique : 2:00", "Cœur à l'eau", "Sécurité d'abord…", "Élan « doux » – 10 €"):
                assert text in texts[0], (text, texts[0])
            assert "Statique 1:00, puis 25 m" in texts[0] and "Objectifs de fin de formation" in texts[0] and safety in texts[0]
            assert "Distance" not in texts[0] and "Série" not in texts[0] and "OBJECTIF DU JOUR" not in texts[0]
            assert all("5 janvier 2027, Encadrant" in text for text in texts)
            # Another goal is shown, and hidden again when it is emptied
            page.fill("#xo", "Hypercapnie")
            assert "Objectif du jour : Hypercapnie".lower() in page.inner_text("#fiche").lower()
            assert "OBJECTIF DU JOUR : HYPERCAPNIE" in pdf_pages(download(page, "Télécharger en PDF").path())[1]
            page.fill("#xo", "")
            assert "objectif du jour" not in page.inner_text("#fiche").lower()
            # Nothing is dropped silently
            page.fill("#xo", "Dauphin 🐬")
            page.click("button:text-is('Télécharger en PDF')")
            assert "certains caractères : 🐬." in page.inner_text("[role=status] .alerte")
            assert "🐬" in page.inner_text("#fiche")
            # The title of the page comes back, and an empty title gives the type of session
            step_back(page)
            assert page.title() == "Bord de bassin"
            page.fill("#ti", "🐬")
            show_print(page)
            assert page.title() == "2027-01-05-Seance-statique", page.title()
            step_back(page)
            page.fill("#ti", "Œufs & apnée / été")
            show_print(page)
            assert page.title() == "2027-01-05-OEufs-apnee-ete", page.title()
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def safety_page():
    """Texts of the safety page: changed in a session, default ones set by the administrator, and lines that always stay."""
    url = "http://localhost:8788"
    always, alert = "Jamais d'hyperventilation, jamais d'apnée sans surveillance.", "Alerte : poste de secours, 15 ou 112"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8788", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env,
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone():
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block").new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.set_default_timeout(8000)
                return page

            def shot(page, name):
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"{name}.png"), full_page=True)

            db = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")

            def store(page, change):
                sent(page)
                page.evaluate("() => { const db = JSON.parse(localStorage.getItem('bassin-2')); " + change + "; localStorage.setItem('bassin-2', JSON.stringify(db)) }")
                page.reload()

            rows = lambda page: page.locator("#fiche .su tbody tr").evaluate_all(
                "l => l.map(r => [...r.cells].map(c => [...c.querySelectorAll('p')].map(x => x.textContent).join('|') || c.textContent))")

            def files(page, *lines):
                """The same lines in the PDF, in the Word file and when printing. Returns the number of pages."""
                texts = pdf_pages(download(page, "Télécharger en PDF").path())
                with zipfile.ZipFile(download(page, "Télécharger en Word").path()) as word:
                    document = word.read("word/document.xml").decode()
                ElementTree.fromstring(document)
                for line in lines:
                    assert line in " ".join(texts[1:]).replace("\n", " "), line
                    assert line in document, line
                printed = len(re.findall(rb"/Type\s*/Page\b", page.pdf(prefer_css_page_size=True)))
                return len(texts), printed

            admin = phone()
            admin.goto(f"{url}/#code={code}")
            admin.fill("#mdp-password", "david's password")
            admin.click("text=Enregistrer")
            open_admin(admin, "Page sécurité")
            step_back(admin)
            for name in ("Old", "Mine"):
                paste(admin, f"# {name} | 20:00-21:00, statique\n## Step | 5")
                step_back(admin)
            session = lambda name: next(s for s in db(admin)["seances"] if s["titre"] == name)

            def edit(name):
                go_home(admin)
                edit_row(admin.locator(".ligne", has_text=name).first)

            # Nothing changed: the texts of before, and the line that is always printed
            edit("Mine")
            show_print(admin)
            provided = [
                ["Prérequis sécurité", "O2|POS|Sac de secours|Moyen de communication", ""],
                ["Sécurité", "Toujours", always],
                ["", "Avant l'apnée", "Pas d'hyperventilation"],
                ["", "Pendant l'apnée", "Sortir avant est toujours permis|On n'accélère pas pour finir"],
                ["", "Protocole de sortie", "Appui, prise d'air qu'on garde, respiration|Signe OK + « OK tout va bien »"],
                ["", "En cas de problème", f"Sortir de l'eau, maintien des voies aériennes|{alert}|Oxygène, DAE si besoin"],
                ["Notes", "", ""]]
            assert rows(admin) == provided, rows(admin)
            assert files(admin, always, alert, "Pas d'hyperventilation") == (2, 2)

            # Changed from the print page
            admin.click("text=Modifier la page sécurité")
            assert always in admin.inner_text(".page") and alert in admin.inner_text(".page")
            admin.fill("#se-avant", "Respiration calme\n\n  Pas d'hyperventilation ")
            admin.fill("#se-aCote", "Vérifier la bouteille")
            admin.fill("#se-notes", "Ligne 3 réservée\nMatériel : planches")
            admin.fill("#se-probleme", f"Sortir de l'eau\n{alert}")
            admin.fill("#se-sortie", "")
            admin.locator("#se-sortie").blur()
            assert admin.input_value("#se-sortie").startswith("Appui, "), "An emptied safety field gets its default text back"
            mine = {"avant": ["Respiration calme", "Pas d'hyperventilation"], "aCote": ["Vérifier la bouteille"],
                    "notes": ["Ligne 3 réservée", "Matériel : planches"], "probleme": ["Sortir de l'eau", alert]}
            assert session("Mine")["secu"] == mine and "secu" not in session("Old")
            shot(admin, "safety-session")
            step_back(admin)
            changed = [list(row) for row in provided]
            changed[0][2], changed[2][2] = "Vérifier la bouteille", "Respiration calme|Pas d'hyperventilation"
            changed[5][2], changed[6][2] = f"Sortir de l'eau|{alert}", "Ligne 3 réservée|Matériel : planches"
            assert rows(admin) == changed, rows(admin)
            assert files(admin, always, alert, "Vérifier la bouteille", "Ligne 3 réservée", "Matériel : planches") == (2, 2)
            shot(admin, "safety-sheet")
            step_back(admin)

            # Kept in a copy, a template, a session made from it, and a debrief
            action(admin, "Dupliquer")
            assert session("Mine (copie)")["secu"] == mine
            action(admin, "Enregistrer comme modèle")
            assert db(admin)["modeles"][-1]["secu"] == mine
            admin.click("button:text-is('Créer une séance')")
            assert db(admin)["seances"][-1]["secu"] == mine
            launch(admin)
            assert db(admin)["cours"]["secu"] == mine
            store(admin, "db.cours = null")

            # Default texts, in both languages: followed by the fields that were not changed
            open_admin(admin, "Page sécurité")
            admin.fill("#sc-fr-pendant", "Remonter dès que besoin")
            admin.fill("#sc-fr-avant", "Nouveau texte")
            admin.fill("#sc-fr-sortie", "")
            assert not admin.is_visible("#sc-en-notes")
            admin.select_option("#autre-langue", "en")
            admin.fill("#sc-en-notes", "English note")
            # Nothing is saved before the old and the new safety texts have been compared
            kept = lambda: admin.evaluate("async () => (await (await fetch('/api/templates')).json()).sheet")
            admin.click("button:text-is('Enregistrer')")
            compared = admin.locator("#verif").inner_text()
            assert all(t in compared for t in ("Avant", "Pas d'hyperventilation", "Après", "Nouveau texte", "Remonter dès que besoin", "English note")), compared
            assert "sortie" not in compared, "An emptied field gets the provided text back"
            shot(admin, "safety-confirm")
            assert kept() == {}
            admin.fill("#sc-fr-pendant", "Remonter dès que besoin, sans attendre")
            admin.click("text=Confirmer ces consignes de sécurité")
            assert "sans attendre" in admin.locator("#verif").inner_text() and kept() == {}, "Changed since: compared again"
            admin.fill("#sc-fr-pendant", "Remonter dès que besoin")
            admin.click("button:text-is('Enregistrer')")
            admin.click("text=Confirmer ces consignes de sécurité")
            admin.locator("text=Textes enregistrés.").wait_for()
            assert admin.input_value("#sc-fr-sortie").startswith("Appui, ")
            shot(admin, "safety-admin")
            step_back(admin)
            edit("Old")
            show_print(admin)
            followed = [list(row) for row in provided]
            followed[2][2], followed[3][2] = "Nouveau texte", "Remonter dès que besoin"
            assert rows(admin) == followed, rows(admin)
            go_home(admin)
            edit_row(admin.locator(".ligne", has=admin.locator("button", has_text=re.compile("^Mine(?! \\()"))).first)
            admin.click("text=Rendre publique")
            admin.click("text=Visible par tous, sûr ?")
            sent(admin)

            # A visitor sees the texts of a public session, offline too, in English too, and cannot change them
            visitor = phone()
            ready(visitor, url, ("/api/public", "/api/templates"))
            assert not visitor.locator("button:text-is('Page sécurité')").count()
            visitor.route("**/api**", lambda route: route.abort())
            open_public(visitor)
            visitor.locator(".ligne > button", has_text="Mine").click()
            show_print(visitor)
            changed[3][2] = "Remonter dès que besoin"
            assert rows(visitor) == changed, rows(visitor)
            assert not visitor.locator("text=Modifier la page sécurité").count()
            store(visitor, "db.lang = 'en'")
            paste_page(visitor)
            visitor.fill("#imp", "# English | 20:00-21:00, static\n## Step | 5")
            visitor.click("button:text-is('Add')")
            show_print(visitor)
            english = rows(visitor)
            assert english[1] == ["Safety", "Always", "Never hyperventilate, never hold your breath without supervision."], english
            assert english[5][2].split("|")[1] == "Alert: lifeguards, local emergency number (112 in Europe)" and english[6] == ["Notes", "", "English note"]

            # Too long for one page: a message, and nothing removed
            action(admin, "Page sécurité")
            for key in ("avant", "pendant", "sortie"):
                admin.fill(f"#se-{key}", "\n".join(f"{key} {i}" for i in range(30)))
            step_back(admin)
            show_print(admin)
            assert "La page sécurité dépasse une page." in admin.inner_text("[role=status] .alerte")
            assert not admin.locator("text=Les exercices ne tiennent pas").count()
            pages = files(admin, *(f"{key} {i}" for key in ("avant", "pendant", "sortie") for i in range(30)), "Matériel : planches", alert)
            assert min(pages) > 2, pages
            admin.click("text=Modifier la page sécurité")
            admin.click("text=Revenir aux textes par défaut")
            admin.click("text=Sûr ?")
            assert "secu" not in session("Mine")
            sent(admin)

            # Provided texts again
            step_back(admin)
            step_back(admin)
            step_back(admin)
            open_admin(admin, "Page sécurité")
            admin.click("text=Revenir aux textes fournis")
            admin.click("text=Confirmer ces consignes de sécurité")
            admin.locator("text=Textes enregistrés.").wait_for()
            assert admin.input_value("#sc-fr-avant") == "Pas d'hyperventilation" and admin.input_value("#sc-en-notes") == ""
            # An export keeps the texts, and unexpected values are dropped
            step_back(admin)
            open_setting(admin, "Mes données")
            exported = json.loads(Path(download(admin, "Exporter mes données").path()).read_text())
            assert next(s for s in exported["seances"] if s["titre"] == "Mine (copie)")["secu"] == mine
            odd = {"id": "odd", "titre": "Odd", "debut": "20:00", "fin": "21:00", "ex": [],
                   "secu": {"avant": ["A", 3, " "], "pendant": [], "notes": [], "other": ["x"], "sortie": "text"}}
            admin.set_input_files("#fic", {"name": "odd.json", "mimeType": "application/json",
                                           "buffer": json.dumps({"app": "apnea-deck", "format": 1, "seances": [odd]}).encode()})
            admin.click("button:text-is('Importer')")
            assert session("Odd")["secu"] == {"avant": ["A"], "notes": []}
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def local_page(browser, errors, clock=False, **options):
    """A phone without a server: everything stays in the page."""
    page = browser.new_context(**{"viewport": {"width": 384, "height": 800}, "locale": "fr-FR", "service_workers": "block", **options}).new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api**", lambda route: route.abort())
    # Counts the beeps, and records what the phone says
    page.add_init_script("""window.beeps = 0; window.said = []; const start = OscillatorNode.prototype.start;
        OscillatorNode.prototype.start = function (...a) { beeps++; return start.apply(this, a) };
        window.voices = [{ name: "fr", lang: "fr-FR", localService: true }, { name: "en", lang: "en_GB", localService: true }, { name: "net", lang: "fr-FR", localService: false }];
        Object.defineProperty(window, "speechSynthesis", { value: { getVoices: () => voices, addEventListener() {}, cancel() { said.push("-") }, speak(u) { if (u.text.trim()) said.push(u.voice.name + ": " + u.text) } } });
        window.SpeechSynthesisUtterance = class { constructor(t) { this.text = t } };""")
    page.set_default_timeout(8000)
    if clock:
        page.clock.install()
    return page


def paste(page, source):
    paste_page(page)
    page.fill("#imp", source)
    page.click("button:text-is('Ajouter')")


def launch(page, now=True):
    view(page)
    if page.locator("text=Caler le début sur maintenant").count():
        page.click("text=Caler le début sur maintenant")
    page.click("text=Démarrer la séance")


def running_timer():
    url = "http://localhost:8777"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8777"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors, clock=True)
            page.goto(url)
            paste(page, """# Timer | 12:00-13:00, statique
## Sets | 10
> 3 x 1:00 récup 0:30
## Free | 5
> libre
## Breaths | 5
> 3 x 0:20 inspirations 4
## Swim | 5
> 2 x 25 m départ 1:00
## Talk | 5
## Last | 5
> pause 5:00""")
            launch(page)
            stored = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2')).cours")
            seconds = lambda i="#temps": sum(int(x) * k for x, k in zip(page.inner_text(i).split(":"), (60, 1)))
            near = lambda a, b: abs(a - b) <= 3
            warning = "Chrono interrompu, remis en pause. Vérifiez où en est le groupe avant de relancer."
            skip = lambda s: page.clock.run_for(int(s * 1000))
            def next_step():
                page.locator(".bas .fort").click()
                if page.locator(".bas .fort", has_text="sûr").count():
                    page.locator(".bas .fort").click()

            # A session that has never been interrupted
            assert page.inner_text("#temps") == "1:00" and not page.locator("#coupe").count()
            page.click("#go")
            skip(20)
            assert near(seconds(), 40)
            # The timer goes on while the programme is open, and beeps at the change of phase
            page.click("text=Programme")
            assert near(seconds("#mtemps"), 40) and "Apnée · 1 sur 3" in page.inner_text("#mphase")
            before = page.evaluate("beeps")
            skip(45)
            assert "Récupération" in page.inner_text("#mphase") and near(seconds("#mtemps"), 25), page.inner_text("#mini")
            assert page.evaluate("beeps") == before + 4, "Three short beeps, then the change of phase"
            # Changing the programme does not touch it
            page.locator(".carte.avenir >> text=Passer").last.click()
            page.locator(".carte.avenir >> text=+5").first.click()
            page.click("text=+ Ajouter un exercice après celui-ci")
            assert near(seconds("#mtemps"), 25), "Still visible while choosing an exercise"
            step_back(page)
            step_back(page)
            assert near(seconds(), 25) and page.inner_text("#go") == "Pause"

            # Reload: paused, at the same place, whatever the time spent closed
            skip(30)
            assert "2 sur 3" in page.inner_text("#phase")
            left = seconds()
            page.reload()
            skip(60)
            assert near(seconds(), left) and page.inner_text("#go") == "Démarrer" and "2 sur 3" in page.inner_text("#phase")
            assert page.inner_text("#coupe") == warning
            page.reload()
            assert page.inner_text("#coupe") == warning, "The warning stays until someone reacts"
            page.click("#go")
            assert not page.locator("#coupe").count()
            skip(5)
            assert near(seconds(), left - 5)
            # Paused by hand, then reloaded: same place, nothing to warn about
            page.click("#go")
            left = seconds()
            skip(1)
            page.reload()
            assert seconds() == left and not page.locator("#coupe").count()

            # An incident stops it from the programme as well
            page.click("#go")
            page.click("text=Programme")
            page.click("#mini .danger")
            assert "Chronos arrêtés" in page.inner_text("#urgence")
            page.click("text=Fermer")
            left = seconds("#mtemps")
            skip(5)
            assert seconds("#mtemps") == left
            page.click("#go2")
            assert seconds() == left

            # The end of the sets
            page.click("#go")
            skip(300)
            assert page.inner_text("#phase") == "Séries terminées"
            page.reload()
            assert page.inner_text("#phase") == "Séries terminées"

            # Free timer: counts up
            next_step()
            page.click("#go")
            skip(12)
            page.reload()
            assert near(seconds(), 12) and page.locator("#coupe").count()
            page.click("text=Remettre à zéro")
            assert seconds() == 0 and not page.locator("#coupe").count()

            # Counted breaths: the recovery waits for the instructor
            next_step()
            page.click("#go")
            skip(26)
            page.reload()
            assert "Récupération" in page.inner_text("#phase") and near(seconds(), 6)
            page.click("#go")
            assert page.inner_text("#go") == "Départ"

            # Another step: its own timer, from the beginning
            next_step()
            assert "25 m" in page.inner_text("#phase") and seconds() == 60 and page.inner_text("#go") == "Démarrer"
            page.click("#go")
            skip(10)
            page.reload()
            assert near(seconds(), 50)
            # Moving to another step from the programme stops it
            page.click("#go")
            page.click("text=Programme")
            page.locator(".carte", has_text="Talk").locator("text=Y aller").click()
            page.locator(".carte", has_text="Talk").locator("text=Sûr ?").click()
            assert page.inner_text("h2") == "Talk" and not page.locator("#chrono").count() and "chrono" not in stored()
            before = page.evaluate("beeps")
            skip(120)
            assert page.evaluate("beeps") == before, "No beep from the previous step"
            page.click("text=Programme")
            assert page.locator("#mini .danger").count() and not page.locator("#mtemps").count()
            page.click("text=Retour à la séance")

            # A session started with the previous version, and a position that makes no sense
            for odd in (None, {"et": "?"}, {"ph": 99}, {"s": 9999}, {"ch": "{}"}):
                page.evaluate("""odd => { const db = JSON.parse(localStorage.getItem("bassin-2")), c = db.cours, e = c.et[0];
                    c.k = 0; e.st = "cours"; e.rf = null; c.chrono = odd && { et: e.id, ch: JSON.stringify(e.ch), ph: 1, s: 5, v: true, ...odd }; if (!odd) delete c.chrono;
                    localStorage.setItem("bassin-2", JSON.stringify(db)); addEventListener("pagehide", e => e.stopImmediatePropagation(), true) }""", odd)
                page.evaluate("Storage.prototype.setItem = () => {}")
                page.reload()
                assert page.inner_text("#temps") == "1:00" and "1 sur 3" in page.inner_text("#phase") and page.inner_text("#go") == "Démarrer", odd
            page.click("text=Fin")
            page.click("text=Sûr ?")
            page.click("text=Enregistrer le bilan")
            assert "chrono" not in page.evaluate("JSON.parse(localStorage.getItem('bassin-2')).bilans[0]")
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


CONTRAST = """() => {
    const rgb = c => c.match(/[\\d.]+/g).map(Number), light = c => { const [r, g, b] = c.slice(0, 3).map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b };
    const under = e => { for (; e; e = e.parentElement) { const c = rgb(getComputedStyle(e).backgroundColor); if (c.length < 4 || c[3]) return c } return [0, 0, 0] };
    return [...document.querySelectorAll("body *")].filter(e => e.offsetParent && !e.closest("#fiche, #urgence, svg, option, .passe") && ([...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) || /INPUT|SELECT|TEXTAREA/.test(e.tagName)))
        .map(e => { const a = light(rgb(getComputedStyle(e).color)), b = light(under(e)); return [(Math.max(a, b) + .05) / (Math.min(a, b) + .05), e.tagName + "." + e.className + "#" + e.id + " " + e.textContent.slice(0, 40)] }).filter(([c]) => c < 7) }"""


def incidents():
    url = "http://localhost:8783"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8783"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors, clock=True)
            # No network at all: local_page cuts the API
            page.goto(url)
            long_name = "Chifoumi" * 12
            paste(page, f"""# Pool | 12:00-13:00, statique
## Sets | 10
> 3 x 1:00 récup 0:30
## {long_name} | 5""")
            db = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            lines = lambda: page.locator(".incident b").all_inner_texts()
            clock = lambda: page.evaluate("new Date().toTimeString().slice(0, 5)")
            def home():
                while not page.locator("#accueil").count():
                    step_back(page)
            def start():
                home()
                # Sessions already done are folded
                page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
                page.locator(".ligne > button", has_text="Pool").first.click()
                if page.locator("text=Caler le début sur maintenant").count():
                    page.click("text=Caler le début sur maintenant")
                page.click("text=Démarrer la séance")
            def report(button="#live .danger"):
                page.click(button)
                assert "Chronos arrêtés" in page.inner_text("#urgence") and page.locator("#urgence li").count() == 5
                moment = clock()
                page.click("text=Fermer")
                return moment
            def finish():
                page.click("#live .haut button:has-text('Fin')")
                page.click("text=Sûr ?")
                page.wait_for_selector("#rem")

            # Nothing reported: nothing shown, and the usual confirmation
            start()
            finish()
            assert not lines() and "inc" not in db()["cours"]
            page.click("text=Terminer sans bilan")
            page.click("button:text-is('Confirmer')")
            assert db()["cours"] is None

            # From the session, then from the programme, with and without a timer, and after a reload
            start()
            page.click("#go")
            first = report()
            page.clock.run_for(120_000)
            page.click("text=Programme")
            second = report("#mini .danger")
            page.click("#go2")
            page.reload()
            page.locator(".bas .fort").click()
            page.clock.run_for(60_000)
            third = report()
            finish()
            expected = [f"Incident signalé à {first}, pendant Sets", f"Incident signalé à {second}, pendant Sets", f"Incident signalé à {third}, pendant {long_name}"]
            assert lines() == expected and first != second != third, lines()
            assert page.evaluate("[...document.querySelectorAll('.incident')].every(x => x.scrollWidth <= x.clientWidth)"), "A long name fits on a phone"
            page.click("text=Copier le bilan")
            copied = page.locator("textarea").first.input_value()
            assert "\n".join(expected) in copied, copied
            step_back(page)

            # A mistake is removed, with a confirmation
            page.click(".incident >> nth=1 >> text=Retirer")
            assert len(lines()) == 3
            page.click(".incident >> nth=1 >> text=Sûr ?")
            assert lines() == [expected[0], expected[2]]
            if folder_shots := os.environ.get("APNEA_DECK_SHOTS"):
                page.screenshot(path=folder_shots + "/incident.png")

            # A new session made from the debrief knows nothing about it
            page.click("text=En faire une nouvelle séance")
            assert "incident" not in json.dumps(db()["seances"]).lower() and not any("inc" in s for s in db()["seances"])
            home()
            page.click("text=Reprendre")
            page.click("text=Enregistrer le bilan")
            page.click("#bilans > summary")
            page.locator("#bilans button", has_text="Pool").last.click()
            assert lines() == [expected[0], expected[2]]
            for _ in range(2):
                page.click(".incident >> nth=0 >> text=Retirer")
                page.click(".incident >> nth=0 >> text=Sûr ?")
            assert not lines() and "inc" not in db()["bilans"][0]

            # Leaving without a debrief says what is lost, in the debrief and on the home page
            start()
            report()
            finish()
            page.click("text=Terminer sans bilan")
            page.click("text=Incident non gardé, sûr ?")
            assert db()["cours"] is None and len(db()["bilans"]) == 1
            start()
            report()
            page.reload()
            finish()
            step_back(page)
            page.click("text=Abandonner")
            page.click("text=Incident non gardé, sûr ?")
            assert db()["cours"] is None

            # The instructions appear even when the phone can store nothing
            start()
            page.evaluate("() => { Storage.prototype.setItem = () => { throw new Error('full') } }")
            report()
            finish()
            assert len(lines()) == 1

            english = local_page(browser, errors, locale="en-GB")
            english.goto(url)
            paste_page(english)
            english.fill("#imp", "# Pool | 12:00-13:00, static\n## Game | 10")
            english.click("button:text-is('Add')")
            view(english)
            if english.locator("text=Start from now").count():
                english.click("text=Start from now")
            english.click("text=Start the session")
            english.click("text=Incident")
            english.click("text=Close")
            english.click("#live .haut button >> nth=0")
            english.click("text=Sure?")
            assert re.fullmatch(r"Incident reported at \d\d:\d\d, during Game", english.inner_text(".incident b"))
            english.click("text=Finish without a debrief")
            english.click("text=Incident not kept, sure?")
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def dark_display():
    url = "http://localhost:8772"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8772"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors, clock=True, color_scheme="dark")
            page.goto(url)
            background = lambda: page.evaluate("getComputedStyle(document.body).backgroundColor")
            LIGHT, DARK = "rgb(255, 255, 255)", "rgb(0, 0, 0)"
            assert open_settings(page).input_value("#vue") == "auto" and background() == DARK, "Like the phone by default"
            choose(page, "#vue", "")
            page.reload()
            assert open_settings(page).input_value("#vue") == "" and background() == LIGHT, "Light is kept when chosen, even if the phone is dark"
            # Android browsers can darken a light page by themselves: "canvas" shows the colour really painted
            phone = page.context.new_cdp_session(page)
            phone.send("Emulation.setAutoDarkModeOverride", {"enabled": True})
            painted = page.evaluate("() => { const d = document.body.appendChild(document.createElement('div')); d.style.backgroundColor = 'canvas'; const c = getComputedStyle(d).backgroundColor; d.remove(); return c }")
            assert painted == LIGHT, ("The browser must not darken the light display", painted)
            phone.send("Emulation.setAutoDarkModeOverride", {"enabled": False})
            choose(page, "#vue", "auto")
            assert background() == DARK
            page.emulate_media(color_scheme="light")
            until(page, "() => getComputedStyle(document.body).backgroundColor === 'rgb(255, 255, 255)'")
            paste(page, """# Colours | 12:00-13:00, statique, niveaux AP
## Sets | 10
Calm
! Never alone
> 2 x 1:00 récup 0:30
## Swim | 60
> 3 x 25 m inspirations 4""")
            look = lambda i: page.evaluate("i => { const l = []; for (const e of document.querySelectorAll(i + ',' + i + ' *')) { const s = getComputedStyle(e); l.push(s.color + s.backgroundColor + s.borderTopColor) } return l }", i)
            show_print(page)
            sheet = look("#fiche")
            step_back(page)
            launch(page)
            page.click("text=Incident")
            incident = look("#urgence")
            page.click("text=Fermer")

            page.evaluate("localStorage.setItem('bassin-affichage', 'sombre')")
            page.reload()
            assert background() == DARK, "Kept after a reload"
            def readable(where):
                weak = page.evaluate(CONTRAST)
                assert not weak, (where, weak)
            readable("paused")
            page.click("#go")
            readable("breath-hold")
            colours = [page.evaluate("getComputedStyle(document.getElementById('chrono')).backgroundColor")]
            page.clock.run_for(52_000)
            readable("last seconds")
            colours.append(page.evaluate("getComputedStyle(document.getElementById('chrono')).backgroundColor"))
            page.clock.run_for(12_000)
            readable("recovery")
            colours.append(page.evaluate("getComputedStyle(document.getElementById('chrono')).backgroundColor"))
            assert colours[0] == colours[1] != colours[2], colours
            page.click("text=Objectifs")
            readable("goals")
            page.click("text=Incident")
            assert look("#urgence") == incident, "Same incident screen"
            page.click("text=Fermer")
            for state in "012":
                page.evaluate("s => document.getElementById('ecart').dataset.r = s", state)
                readable("lateness " + state)
            page.evaluate("() => { const d = JSON.parse(localStorage.getItem('bassin-2')), e = d.cours.et[0]; e.ch = null; localStorage.setItem('bassin-2', JSON.stringify(d)) }")
            page.reload()
            readable("time left")
            page.clock.run_for(700_000)
            readable("time exceeded")
            page.click(".bas button:first-child")
            readable("programme")
            page.click("text=Retour à la séance")
            page.click("text=Fin")
            page.click("text=Sûr ?")
            readable("debrief")
            page.click("text=Enregistrer le bilan")
            readable("home")
            page.click("summary")
            edit_row(page.locator(".ligne").first)
            readable("session")
            show_print(page)
            readable("print page")
            assert look("#fiche") == sheet, "Same printed sheet"
            page.emulate_media(media="print")
            assert background() == LIGHT
            page.emulate_media(media="screen")
            step_back(page)
            page.locator(".carte .ouvre").last.click()
            readable("exercise")
            step_back(page)
            step_back(page)
            open_library(page)
            readable("library")
            step_back(page)
            open_templates(page)
            page.locator(".pile button").first.click()
            readable("template")
            step_back(page)
            step_back(page)
            go_home(page).click("button:text-is('Aide')")
            readable("help")
            step_back(page)
            choose(page, "#langue", "en")
            choose(page, "#vue", "")
            assert background() == LIGHT
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def voice():
    url = "http://localhost:8773"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8773"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors, clock=True)
            page.goto(url)
            db = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            def said():
                page.clock.run_for(1000)
                words = page.evaluate("said.splice(0)")
                return [w for w in words if w != "-"]
            def run(seconds):
                page.clock.run_for(int(seconds * 1000))
                return said()
            def step():
                page.locator(".bas .fort").click()
                if page.locator(".bas .fort", has_text="sûr").count():
                    page.locator(".bas .fort").click()
                said()

            paste(page, """# Voice | 12:00-13:00, dynamique
## Regular | 10
> 3 départ 1:00
## Sign | 5
> 2 x 25 m départ 1:00
## Gap | 5
> 2 x 25 m départ 1:00 écart 0:10
## Breaths | 5
> 2 x 0:40 inspirations 4
## Static | 5
> 2 x 1:00 récup 0:20""")
            assert "voix" not in db()["seances"][-1] and not page.is_checked("#voix input"), "Off by default"
            field(page, "#pli-sons label:text-is('Annonces vocales')").click()
            assert db()["seances"][-1]["voix"] == {"departs": True, "reste": [30, 10], "derniere": True, "statique": False}
            assert "elle ne remplace pas la surveillance" in page.inner_text("#voix")
            page.click("text=Essayer la voix")
            assert said() == ["fr: 30 secondes"]
            page.evaluate("voices.shift()")
            page.click("text=Essayer la voix")
            assert said() == [] and "Pas de voix hors réseau" in page.inner_text("#voix"), "A voice that needs the network is not used"
            page.evaluate("voices.unshift({ name: 'fr', lang: 'fr-FR', localService: true })")

            # Copies and templates keep it, and changing the copy does not touch the original
            action(page, "Enregistrer comme modèle")
            field(page, "#vx0").fill("20")
            field(page, "#vx1").fill("")
            assert db()["modeles"][-1]["voix"]["reste"] == [20] and db()["seances"][-1]["voix"]["reste"] == [30, 10]
            step_back(page)
            step_back(page)
            edit_row(page.locator(".ligne").last)

            launch(page)
            said()
            page.click("#go")
            assert said() == ["fr: Premier nageur, série 1"]
            assert run(34) == ["fr: 30 secondes"] and run(18) == ["fr: 10 secondes"]
            assert run(7) == ["fr: Premier nageur, série 2"]
            page.click("text=Couper la voix")
            assert run(40) == []
            page.click("text=Remettre la voix")
            assert run(21) == ["fr: 10 secondes", "fr: Premier nageur, série 3. Dernière série"]
            page.click("#go")
            assert run(60) == [], "Silent while paused"
            # The voice also works from the programme
            page.click("#go")
            page.click(".bas button:first-child")
            assert run(30) == ["fr: 30 secondes"]
            page.click("#go2")
            # An incident silences it at once
            page.click("text=Incident")
            assert "-" in page.evaluate("said") and run(60) == []
            page.click("text=Fermer")

            # Waiting for the OK sign, or for the instructor: never told to go
            step()
            page.click("#go")
            assert run(5) == []
            assert run(56) == ["fr: 30 secondes", "fr: 10 secondes", "fr: Dernière série"]
            step()
            page.click("#go")
            assert said() == ["fr: Premier nageur, série 1"] and run(59) == ["fr: 30 secondes", "fr: 10 secondes", "fr: Premier nageur, série 2. Dernière série"]
            step()
            page.click("#go")
            assert run(41) == ["fr: 30 secondes", "fr: 10 secondes", "fr: Récupération"], "A timed swim is not static"
            page.click("#go")
            assert run(3) == ["fr: Dernière série"]
            # A static exercise, even in a dynamic session: silent during the breath-hold
            step()
            page.click("#go")
            assert said() == ["fr: Départ 1"] and run(57) == []
            assert run(3) == ["fr: Récupération"] and run(10) == ["fr: 10 secondes"]
            page.evaluate("said.splice(0)")
            beeps = page.evaluate("beeps")
            assert run(9) == ["fr: Départ 2. Dernière série"] and page.evaluate("beeps") == beeps + 4, "The beeps do not change"
            # The screen was off: what is late is not said
            page.clock.fast_forward(70_000)
            assert said() == []

            # In a static session, unless it is asked for. Then in English
            page.click("text=Fin")
            page.click("text=Sûr ?")
            page.click("text=Enregistrer le bilan")
            assert "muet" not in db()["bilans"][-1]
            choose(page, "#langue", "en")
            paste_page(page)
            page.fill("#imp", "# S | 12:00-13:00, static\n## Sets | 10\n> 2 x 1:00 recovery 0:20")
            page.click("button:text-is('Add')")
            field(page, "#pli-sons label:text-is('Voice announcements')").click()
            page.click("text=Also during static breath-holds")
            page.click("text=Starts and recoveries")
            view(page)
            if page.locator("text=Start from now").count():
                page.click("text=Start from now")
            page.click("text=Start the session")
            page.click("#go")
            assert run(78) == ["en: 30 seconds", "en: 10 seconds", "en: 10 seconds"]
            assert run(5) == ["en: Last set"]
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def cycles():
    url = "http://localhost:8774"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8774"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone():
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR").new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                ready(page, url)
                return page
            a = phone()
            db = lambda page=a: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            names = lambda page=a: page.locator(".carte h3").all_inner_texts()
            home = lambda page=a: go_home(page)
            for title, kind in (("One", "statique"), ("Two", "dynamique"), ("Three", "statique")):
                paste(a, f"# {title} | 12:00-13:00, {kind}\n## Step | 5")
                home()

            a.click("text=Nouveau cycle")
            a.fill("#ct", "Six weeks")
            a.fill("#cb", "Longer sets")
            assert "N'y écrivez aucun nom d'élève ni information de santé" in a.inner_text(".page")
            a.click("label.coche:has-text('AP') >> nth=0")
            for title in ("One", "Two"):
                a.click("text=Ajouter une séance")
                a.click(f".pile button:has-text('{title}')")
            # A session made in the cycle, then back to it
            new_session(a)
            a.click("text=Apnée dynamique")
            a.click("text=Séance vide")
            a.fill("#ti", "Made here")
            step_back(a)
            assert names()[-3:] == ["One", "Two", "Made here"] and a.inner_text("#avance") == "0 séances faites sur 3", names()
            a.click("[aria-label='Monter Made here']")
            assert names()[-3:] == ["One", "Made here", "Two"]
            assert a.locator("text=Prochaine : One").count()
            # Progress comes from the sessions themselves
            a.locator(".carte", has_text="One").locator("text=Modifier").click()
            a.click("text=Marquer comme faite")
            step_back(a)
            assert a.inner_text("#avance") == "1 séance faite sur 3" and a.locator("text=Prochaine : Made here").count()
            home()
            a.locator(".ligne > button", has_text="Two").click()
            assert "Cycle « Six weeks »" in a.inner_text("#cycle")
            home()
            assert not [s for s in db()["seances"] if "cycle" in json.dumps(s).lower()], "A session does not know its cycle"

            # One cycle at most for each session
            a.click("text=Nouveau cycle")
            a.click("text=Ajouter une séance")
            a.click(".pile button:has-text('Two')")
            assert "Déjà dans « Six weeks ». La déplacer ici ?" in a.inner_text(".pile")
            a.click("text=Déjà dans")
            assert names()[-1:] == ["Two"]
            home()
            assert "0 séances faites sur 1" in a.locator(".pile > button", has_text="Nouveau cycle").first.inner_text()
            assert "1 séance faite sur 2" in a.locator(".pile > button", has_text="Six weeks").inner_text()

            # Copy: new sessions, without a date, to be done
            a.locator(".pile > button", has_text="Six weeks").click()
            a.click("text=Dupliquer le cycle et ses séances")
            assert a.input_value("#ct") == "Six weeks (copie)" and a.inner_text("#avance") == "0 séances faites sur 2"
            assert len(db()["seances"]) == 6 and len({s["id"] for s in db()["seances"]}) == 6
            # Deleting the cycle keeps them, deleting a session takes it out
            a.click("text=Supprimer le cycle. Ses séances restent.")
            a.click("text=Confirmer la suppression")
            assert len(db()["seances"]) == 6 and len(db()["cycles"]) == 2
            a.locator(".pile > button", has_text="Six weeks").click()
            a.locator(".carte", has_text="Made here").locator("text=Modifier").click()
            action(a, "Supprimer la séance")
            a.click("text=Confirmer la suppression")
            assert a.inner_text("#avance") == "1 séance faite sur 1. Cycle terminé"
            home()
            sent(a)

            # Two phones: the most recent addition wins
            b = phone()
            assert "Longer sets" == [c["but"] for c in db(b)["cycles"] if c["titre"] == "Six weeks"][0]
            a.context.set_offline(True)
            for page, title in ((a, "Six weeks"), (b, "Nouveau cycle")):
                page.locator(".pile > button", has_text=title).first.click()
                page.click("text=Ajouter une séance")
                page.click(".pile button:has-text('Three')")
                page.wait_for_timeout(50)
                home(page)
            sent(b)
            a.context.set_offline(False)
            for page in (a, b):
                ready(page, url)
                sent(page)
                ready(page, url)
                page.locator(".ligne > button", has_text="Three").click()
                assert "Cycle « Nouveau cycle »" in page.inner_text("#cycle")
                home(page)
            # From an open session, without editing it: print, save as a template, duplicate
            before = db()["seances"]
            shown = lambda: a.locator("#actions button").all_inner_texts()
            open_one = lambda: a.locator(".ligne > button", has_text="One").first.click()
            open_one()
            assert shown() == ["Modifier", "Imprimer", "⋯"] and not a.locator("#plus").is_visible()
            a.click("#actions >> text=⋯")
            assert a.locator("#plus button:visible").all_inner_texts() == ["Dupliquer", "Enregistrer comme modèle", "Copier le texte", "Supprimer la séance"]
            step_back(a)
            # The safety page does not need the three dots: it is between the goals and the schedule
            open_one()
            safety = a.locator("button:text-is('Page sécurité')")
            assert safety.count() == 1 and safety.is_visible() and not a.locator("#plus").is_visible()
            assert a.evaluate("document.querySelector('#horaire').previousElementSibling.innerText") == "Page sécurité"
            safety.click()
            assert a.locator("#se-avant").count() == 1
            step_back(a)
            assert a.locator("#horaire").count() == 1
            action(a, "Copier le texte")
            assert "One" in a.input_value("#tx")
            step_back(a)
            a.fill("#pd", "12:10")
            a.dispatch_event("#pd", "change")
            a.click("#actions >> text=Imprimer")
            assert a.locator("text=Télécharger en PDF").count()
            step_back(a)
            action(a, "Enregistrer comme modèle")
            assert db()["modeles"][-1]["titre"] == "One" and "enc" not in db()["modeles"][-1] and db()["seances"] == before
            home()
            open_one()
            action(a, "Dupliquer")
            assert a.input_value("#ti") == "One (copie)"
            copies = [s for s in db()["seances"] if s["titre"] == "One (copie)"]
            assert copies[-1]["debut"] == "12:00" and "faite" not in copies[-1] and len(db()["seances"]) == len(before) + 1
            assert [s for s in db()["seances"] if s["id"] in {b["id"] for b in before}] == before, "The session itself does not change"
            home()
            sent(a)
            # A phone with the data of an earlier version
            a.evaluate("addEventListener('pagehide', e => e.stopImmediatePropagation(), true); const d = JSON.parse(localStorage.getItem('bassin-2')); delete d.cycles; for (const k in d.sync) if (/^cycles/.test(k)) delete d.sync[k]; localStorage.setItem('bassin-2', JSON.stringify(d))")
            ready(a, url)
            assert len(db()["cycles"]) == 2
            assert a.evaluate("document.documentElement.scrollWidth") <= 384
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def cycle_templates():
    """Provided, own and shared cycle templates."""
    url = "http://localhost:8811"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8811", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env, capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone(language="fr-FR"):
                page = browser.new_context(viewport={"width": 320, "height": 700}, locale=language, service_workers="block").new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            def shot(page, name):
                assert page.evaluate("document.documentElement.scrollWidth") <= 320, f"No sideways scrolling: {name}"
                assert page.evaluate(CUT) == [], name
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"cycle-{name}.png"), full_page=True)

            db = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            button = lambda page, name: page.locator(f'button:text-is("{name}")')
            offered = lambda page: page.evaluate("async () => (await (await fetch('/api/templates')).json()).items.filter(i => i.kind === 'cyclesmodeles')")
            bare = lambda session: [{k: v for k, v in e.items() if k != "id"} for e in session["ex"]]

            def library(page, name="Cycles modèles"):
                ready(page, url, ("/api/templates",))
                open_library(page)
                button(page, name).click()

            def confirm(page, name, text="Sûr ?"):
                button(page, name).click()
                button(page, text).click()

            # Both provided cycles, in both languages: order, durations, timers that fit, safety instructions
            a, en = phone(), phone("en-GB")
            expected = {"Relaxation et statique": [78, 80, 83, 75, 83, 74], "Technique et dynamique": [76, 81, 81, 76, 81, 76]}
            for page, names, create in ((a, list(expected), "Créer ce cycle"), (en, ["Relaxation and static", "Technique and dynamic"], "Create this cycle")):
                for name, totals in zip(names, expected.values()):
                    library(page, "Cycles modèles" if page is a else "Cycle templates")
                    page.click(f".pile button:has-text('{name}')")
                    shown = page.locator("details.fed summary small").all_inner_texts()
                    assert [int(re.search(r"(\d+) min", x)[1]) for x in shown] == totals, shown
                    shot(page, f"provided-{name[:4]}-{page.evaluate('document.documentElement.lang')}")
                    button(page, create).click()
                    assert page.input_value("#ct") == name
                    cycle, sessions = db(page)["cycles"][-1], db(page)["seances"][-6:]
                    assert [x["s"] for x in cycle["seances"]] == [s["id"] for s in sessions]
                    for s in sessions:
                        assert not {"date", "faite", "public", "issu"} & set(s) and s["net"] == 1
                        assert [l for l in s["ex"][0]["lignes"] if l[0] == "!"], "The introduction has its safety instructions"
                        for e in s["ex"]:
                            if e["nom"].startswith(("Statique", "Static", "4 x", "2 x", "6 x", "8 x")):
                                assert e["ch"] and any(l[0] == "!" for l in e["lignes"]), e
            static = [s for s in db(a)["seances"] if s["disc"] == "statique"]
            pair = ["! Pas de lestage, l'un surveille, l'autre fait l'apnée", "! Signaux convenus avant de commencer"]
            assert all([l for l in e["lignes"] if l[0] == "!"] == pair for s in static for e in s["ex"] if "binômes" in e["nom"])

            # Changing a session of the cycle leaves the template as it is
            a.locator(".carte >> text=Modifier").first.click()
            a.fill("#ti", "Changée")
            library(a)
            a.click(".pile button:has-text('Technique et dynamique')")
            assert "Changée" not in a.inner_text(".page") and "1. Position et glisse" in a.inner_text(".page")

            # An account, then a cycle with dated, done, public and deleted sessions: nothing private in its template
            a.goto("about:blank")
            a.goto(f"{url}/#code={code}")
            a.fill("#mdp-password", "david's password")
            a.click("button[type=submit]")
            signed_in(a, "david")
            sent(a)
            a.evaluate("""() => { addEventListener('pagehide', e => e.stopImmediatePropagation(), true); const d = JSON.parse(localStorage.getItem('bassin-2')), c = d.cycles[0];
                Object.assign(d.seances.find(s => s.id === c.seances[0].s), {date: '2026-01-05', faite: '2026-01-05', enc: 'Nobody', nageurs: 7, couloirs: 2, prep: 2, repris: ['x/y'], public: true});
                d.seances = d.seances.filter(s => s.id !== c.seances[5].s); localStorage.setItem('bassin-2', JSON.stringify(d)) }""")
            ready(a, url)
            a.click(".pile > button:has-text('Relaxation et statique')")
            shot(a, "cycle")
            button(a, "Enregistrer comme cycle modèle").click()
            mine = db(a)["cyclesmodeles"][0]
            assert [s["titre"] for s in mine["seances"]][::4] == ["Relaxation et premières apnées", "Hypercapnie"]
            assert not re.search(r'"(date|faite|enc|nageurs|couloirs|repris|public|issu)"', json.dumps(mine)), mine
            sent(a)

            # One's own: nothing is kept before saving, and the sessions already made do not change
            before = db(a)["seances"]
            button(a, "Modifier").click()
            a.fill("#ct", "Mon cycle")
            a.locator(".carte >> text=Modifier").first.click()
            a.fill("#ti", "Première")
            a.click(".ouvre >> nth=1")
            a.fill("#mi", "9")
            button(a, "Enregistrer").click()
            shot(a, "session-form")
            button(a, "Revenir au modèle").click()
            shot(a, "form")
            assert db(a)["cyclesmodeles"][0] == mine
            a.click("text=/^‹ /")
            button(a, "Revenir au modèle").click()
            a.locator("[aria-label^='Descendre']").first.click()
            button(a, "Enregistrer").click()
            assert a.locator("h2", has_text="Mon cycle").count()
            changed = db(a)["cyclesmodeles"][0]
            assert changed["id"] == mine["id"] and changed["seances"][1]["titre"] == "Première" and changed["seances"][1]["ex"][1]["min"] == 9
            assert bare(changed["seances"][0]) == bare(mine["seances"][1]) and "brouillon" not in json.dumps(db(a))
            assert db(a)["seances"] == before
            sent(a)

            # Export, then import on a phone without an account
            open_setting(a, "Mes données")
            content = Path(download(a, "Exporter mes données").path()).read_text()
            assert json.loads(content)["cyclesmodeles"] == [changed]
            c = phone()
            ready(c, url)
            for expected_text in ("0 identiques", "0 nouveaux"):
                open_setting(c, "Mes données")
                c.set_input_files("#fic", {"name": "x.json", "mimeType": "application/json", "buffer": content.encode()})
                until(c, "() => document.querySelector('[role=status] p')")
                assert expected_text in c.locator("[role=status] p").first.inner_text()
                if button(c, "Importer").count():
                    button(c, "Importer").click()
            plain = lambda template: [[(e["nom"], e["cat"], e["min"], e["lignes"], bool(e["ch"])) for e in s["ex"]] for s in template["seances"]]
            assert plain(db(c)["cyclesmodeles"][0]) == plain(changed)

            # Shared with everyone: it moves, and a visitor can use it
            library(a)
            a.click("button:has-text('Mon cycle')")
            confirm(a, "Mettre dans les communs", "Visible par tous, sûr ?")
            a.wait_for_selector("button:has-text('Mon cycle') >> text=ajouté aux communs")
            assert db(a)["cyclesmodeles"] == [] and len(offered(a)) == 1
            library(en, "Cycle templates")
            en.click("button:has-text('Mon cycle')")
            assert button(en, "Change for everyone").count() == 0
            button(en, "Create this cycle").click()
            assert len(db(en)["cycles"][-1]["seances"]) == 5

            # A change for everyone: the safety instructions are compared, and a second person is told
            other = phone()
            other.goto(url)
            other.evaluate("""() => fetch('/api/account/login', {method: 'POST', body: JSON.stringify({name: 'david', password: "david's password"}), headers: {'X-Apnea-Deck': '1', 'Content-Type': 'application/json'}})""")
            for page in (a, other):
                library(page)
                page.click("button:has-text('Mon cycle')")
                button(page, "Modifier pour tous").click()
            other.fill("#ct", "Trop tard")
            a.locator(".carte >> text=Modifier").first.click()
            a.click(".ouvre >> nth=0")
            a.fill("#ls", "Aucune hyperventilation")
            button(a, "Enregistrer").click()
            button(a, "Revenir au modèle").click()
            button(a, "Enregistrer").click()
            a.wait_for_selector("text=Vous changez des consignes de sécurité.")
            assert "Sortir avant est toujours permis" in a.inner_text("#verif") and "Sortir avant" in json.dumps(offered(a)[0]["item"]["seances"][0], ensure_ascii=False)
            shot(a, "compare")
            button(a, "Confirmer ces consignes de sécurité").click()
            a.wait_for_selector("#choixbib")
            assert "Sortir avant" not in json.dumps(offered(a)[0]["item"]["seances"][0], ensure_ascii=False)
            button(other, "Enregistrer").click()
            other.wait_for_selector("text=Quelqu'un d'autre vient de modifier ce contenu.")
            assert "Trop tard" not in json.dumps(offered(a))

            # An earlier version, hidden, deleted, restored, taken back. A provided one can be hidden
            a.click("button:has-text('Mon cycle')")
            button(a, "Versions précédentes").click()
            a.locator(".pile button:has-text('Mon cycle')").last.click()
            button(a, "Reprendre cette version").click()
            button(a, "Enregistrer").click()
            button(a, "Confirmer ces consignes de sécurité").click()
            a.wait_for_selector("#choixbib")
            assert "Sortir avant" in json.dumps(offered(a)[0]["item"]["seances"][0], ensure_ascii=False)
            for name in ("Mon cycle", "Technique et dynamique"):
                a.click(f"button:has-text('{name}')")
                confirm(a, "Masquer pour tous")
                a.wait_for_selector(f"button:has-text('{name}') >> text=masqué")
            library(en, "Cycle templates")
            assert en.locator("button:has-text('Mon cycle')").count() == 0 and en.locator("button:has-text('Technique and dynamic')").count() == 0
            a.click("button:has-text('Mon cycle')")
            confirm(a, "Supprimer pour tous", "Disparaît pour tous, sûr ?")
            a.click("text=Modèles supprimés (1)")
            button(a, "Rétablir pour tous").click()
            a.click("button:has-text('Mon cycle')")
            confirm(a, "Retirer des communs")
            a.wait_for_selector("text=Remis dans « Les miens ».")
            assert len(db(a)["cyclesmodeles"]) == 1 and offered(a) == []

            # Deleted, then found again
            sent(a)
            a.click("button:has-text('Mon cycle')")
            confirm(a, "Supprimer ce modèle", "Confirmer la suppression")
            assert db(a)["cyclesmodeles"] == []
            sent(a)
            open_setting(a, "Supprimés récemment")
            shared_row = a.locator(".carte", has_text="Cycle modèle")
            shared_row.locator("text=Restaurer").click()
            shared_row.locator("text=Sûr ?").click()
            a.wait_for_selector("h2:has-text('Mon cycle')")

            # Too large for one request: nothing is saved
            a.evaluate("""() => { addEventListener('pagehide', e => e.stopImmediatePropagation(), true); const d = JSON.parse(localStorage.getItem('bassin-2')), c = d.cycles[0];
                for (const l of c.seances) { const s = d.seances.find(s => s.id === l.s); if (s) s.ex[0].lignes = Array(99).fill('x'.repeat(990)) } localStorage.setItem('bassin-2', JSON.stringify(d)) }""")
            a.goto(url)
            a.click(".pile > button:has-text('Relaxation et statique')")
            button(a, "Enregistrer comme cycle modèle").click()
            assert a.locator("text=Il n'y a plus de place pour cet ajout.").count() and len(db(a)["cyclesmodeles"]) == 1
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def suggested_session():
    """A session put together from the saved exercises, without a network."""
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-proxy-server"])
        errors = []
        page = local_page(browser, errors, viewport={"width": 320, "height": 700})
        page.route("http://local.test/", lambda route: route.fulfill(content_type="text/html", body=(SERVER.parent / "static" / "index.html").read_text()))
        page.goto("http://local.test/")
        db = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
        names = lambda: page.locator("#suggestion h3").all_inner_texts()
        button = lambda name: page.locator(f'button:text-is("{name}")')

        def shot(name):
            assert page.evaluate("document.documentElement.scrollWidth") <= 320, name
            assert page.evaluate(CUT) == [], name
            if os.environ.get("SHOTS"):
                page.screenshot(path=Path(os.environ["SHOTS"], f"suggest-{name}.png"), full_page=True)

        def suggest(kind):
            go_home(page)
            page.click("text=/^(Créer ma première séance|Nouvelle séance|New session)$/")
            page.click(f"text={kind}")
            page.click("text=/^(Proposer une séance|Suggest a session)$/")

        for kind, themes in (("Apnée statique", ["hypercapnie", "relaxation", "mixte"]), ("Apnée dynamique", ["technique", "hypercapnie", "mixte"])):
            suggest(kind)
            assert page.locator("#th option").evaluate_all("l => l.map(o => o.value)") == themes, "Only the themes that have an exercise"
            assert "relisez tout et adaptez la séance avant de l'utiliser" in page.inner_text(".page")
            for theme in themes:
                page.select_option("#th", theme)
                for end, slot in (("21:30", 30), ("22:00", 60), ("22:30", 90), ("23:00", 120)):
                    page.fill("#fi", end)
                    page.dispatch_event("#fi", "change")
                    for _ in range(4):
                        if not names():
                            assert slot == 30 and "trop court" in page.inner_text("#suggestion") and not button("Proposer une autre").is_visible()
                            break
                        used, kinds = names(), [x.split(", ")[-1] for x in page.locator("#suggestion .carte small").all_inner_texts()]
                        total = int(re.search(r"exercices : (\d+) min", page.inner_text("#marge"))[1])
                        assert total <= slot and used[0] == "Introduction" and used[-1] == "Conclusion" and kinds[1] == "Échauffement", used
                        assert "Aucune hyperventilation" in page.inner_text("#suggestion .carte")
                        main = [n for n, k in zip(used, kinds) if k in ("Technique", "Dynamique", "Statique")]
                        assert main and len(set(main)) == len(main) and not any("Examen" in n for n in used)
                        middle = kinds[kinds.index(next(k for k in kinds if k in ("Technique", "Dynamique", "Statique"))):-1]
                        assert all((k == "Récupération") == bool(i % 2) for i, k in enumerate(middle)), kinds
                        button("Proposer une autre").click()
        page.select_option("#th", "hypercapnie")
        for _ in range(3):
            button("Proposer une autre").click()
        shot("dynamic")
        assert db()["seances"] == [], "Nothing is saved before it is used"
        used = names()
        button("Utiliser cette séance").click()
        session = db()["seances"][0]
        assert [e["nom"] for e in session["ex"]] == used and session["titre"] == "Séance dynamique, hypercapnie" and "issu" not in json.dumps(session)
        assert page.input_value("#ti") == session["titre"]

        # A theme is chosen in the form, and one's own exercise is used. A copy of an exam test is not
        go_home(page)
        open_library(page)
        page.click("text=+ Nouvel exercice type")
        page.fill("#nm", "Équilibre")
        page.select_option("#ca", "Technique")
        page.select_option("#po", "statique")
        page.select_option("#th", "technique")
        shot("form")
        page.click("button:text-is('Enregistrer')")
        assert db()["biblio"][0]["theme"] == "technique"
        page.click("button:has-text('Demi-tours')")
        assert "Thème\u00a0: technique" in page.inner_text(".page")
        page.click("text=Copier dans les miens")
        assert page.input_value("#th") == "technique"
        page.select_option("#th", "")
        page.fill("#nm", "Mes virages")
        page.click("button:text-is('Enregistrer')")
        assert "theme" not in db()["biblio"][1]
        page.click("summary:has-text('Épreuves FFESSM')")
        page.locator("details[data-fed=FFESSM] .ligne > button:first-child").first.click()
        page.click("text=Copier dans les miens")
        exam = page.input_value("#nm")
        assert page.locator("#th").count() == 1
        for kind in ("statique", "dynamique"):
            suggest("Apnée " + kind)
            page.fill("#fi", "20:30")
            page.dispatch_event("#fi", "change")
            used = names()
            assert exam not in used and ("Équilibre" in used) == (kind == "statique") and ("Mes virages" in used) == (kind == "dynamique"), used
        suggest("Apnée statique")
        page.select_option("#th", "technique")
        assert names()[3:-1] == ["Équilibre"]

        # Without any warm-up, in English, and in a cycle
        page.evaluate("""() => { addEventListener('pagehide', e => e.stopImmediatePropagation(), true); const d = JSON.parse(localStorage.getItem('bassin-2')); d.lang = 'en'; localStorage.setItem('bassin-2', JSON.stringify(d));
            localStorage.setItem('bassin-communs', JSON.stringify({hidden: ['type-2', 'type-4'], exercises: [{id: 'type-16', deleted: true}]})) }""")
        page.goto("http://local.test/")
        page.click("text=New cycle")
        page.click("button:text-is('New session')")
        page.click("text=Static apnea")
        button("Suggest a session").click()
        assert "needs at least one warm-up" in page.inner_text("#suggestion")
        page.evaluate("""() => { addEventListener('pagehide', e => e.stopImmediatePropagation(), true); localStorage.removeItem('bassin-communs') }""")
        page.goto("http://local.test/")
        page.click(".pile > button:has-text('Nouveau cycle'), .pile > button:has-text('New cycle')")
        page.click("button:text-is('New session')")
        page.click("text=Static apnea")
        button("Suggest a session").click()
        shot("english")
        button("Use this session").click()
        assert db()["cycles"][0]["seances"][-1]["s"] == db()["seances"][-1]["id"]
        assert not errors, errors
        browser.close()


def earlier_versions():
    url = "http://localhost:8775"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8775"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR").new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            ready(page, url)
            db = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            home = lambda: go_home(page)
            def confirm(text):
                page.click(f"button:text-is('{text}')")
                page.click("text=Sûr ?")

            paste(page, "# First | 12:00-13:00, statique\n## Calm | 5\n! Never alone")
            page.evaluate("const d = JSON.parse(localStorage.getItem('bassin-2'))")
            sent(page)
            page.fill("#ti", "Second")
            sent(page)
            # A change that has not been sent yet is sent before looking back
            page.fill("#ti", "Third")
            page.click("text=Versions précédentes")
            until(page, "() => document.querySelectorAll('.pile button').length === 2")
            assert [t.split("\n")[-1] for t in page.locator(".pile button").all_inner_texts()] == ["Second", "First"]
            page.locator(".pile button").last.click()
            assert "Never alone" in page.inner_text(".page") and "La version actuelle est gardée dans la liste." in page.inner_text(".page")
            confirm("Restaurer cette version")
            page.wait_for_selector("#ti")
            assert page.input_value("#ti") == "First" and [s["titre"] for s in db()["seances"]] == ["First"]
            # And back again
            page.click("text=Versions précédentes")
            page.locator(".pile button", has_text="Third").click()
            confirm("Restaurer cette version")
            page.wait_for_selector("#ti")
            assert page.input_value("#ti") == "Third"

            # The other kinds, changed then deleted
            action(page, "Enregistrer comme modèle")
            page.fill("#ti", "Template")
            home()
            page.click("text=Nouveau cycle")
            page.fill("#ct", "Cycle A")
            sent(page)
            page.fill("#ct", "Cycle B")
            page.click("text=Versions précédentes")
            page.locator(".pile button", has_text="Cycle A").click()
            confirm("Restaurer cette version")
            page.wait_for_selector("#ct")
            assert page.input_value("#ct") == "Cycle A"
            home()
            open_library(page)
            page.click("text=+ Nouvel exercice type")
            page.fill("#nm", "Mine")
            page.click("text=Enregistrer")
            page.click(".pile button:has-text('Mine')")
            assert page.locator("text=Versions précédentes").count()
            home()
            page.locator(".ligne > button", has_text="Third").click()
            page.click("text=Caler le début") if page.locator("text=Caler le début").count() else None
            page.click("text=Démarrer la séance")
            page.click("text=Fin")
            page.click("text=Sûr ?")
            page.fill("#rem", "Good")
            page.click("text=Enregistrer le bilan")
            sent(page)
            before = {kind: db()[kind] for kind in ("seances", "biblio", "bilans", "modeles", "cycles")}
            assert all(len(items) == 1 for items in before.values()), before
            page.evaluate("""() => { addEventListener('pagehide', e => e.stopImmediatePropagation(), true); const d = JSON.parse(localStorage.getItem('bassin-2'));
                for (const k of ['seances', 'biblio', 'bilans', 'modeles', 'cycles']) d[k] = []; localStorage.setItem('bassin-2', JSON.stringify(d)) }""")
            ready(page, url)
            sent(page)
            open_setting(page, "Supprimés récemment")
            until(page, "() => document.querySelectorAll('.carte').length === 5")
            step_back(page)

            # Nothing is restored when the server does not answer
            open_setting(page, "Supprimés récemment")
            page.wait_for_selector(".carte")
            page.route("**/api/seances/**", lambda route: route.abort())
            row = page.locator(".carte", has_text="Séance, ")
            row.locator("button").click()
            row.locator("text=Sûr ?").click()
            until(page, "() => document.body.innerText.includes('Impossible pour le moment')")
            assert db()["seances"] == []
            page.unroute("**/api/seances/**")
            for kind in before:
                home()
                open_setting(page, "Supprimés récemment")
                page.wait_for_selector(".carte")
                page.locator(".carte button").last.click()
                page.locator(".carte button").last.click()
                until(page, "() => !document.querySelector('.carte button')?.textContent.match(/Restaurer|Sûr/)")
            home()
            ready(page, url)
            assert {kind: db()[kind] for kind in before} == before

            # Not without a network, nor during a session
            page.click("summary")
            edit_row(page.locator(".ligne").first)
            page.context.set_offline(True)
            page.click("text=Versions précédentes")
            until(page, "() => document.body.innerText.includes('Il faut du réseau pour voir les versions précédentes.')")
            page.context.set_offline(False)
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def export_import():
    url = "http://localhost:8776"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8776", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "secretname"], env=env, capture_output=True, text=True, check=True).stdout.split("#code=")[1].strip()
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone(**options):
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", **options).new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page
            KINDS = ("seances", "biblio", "bilans", "modeles", "cycles", "reperes", "cyclesmodeles")
            db = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            kept = lambda page: {kind: db(page)[kind] for kind in KINDS}
            home = go_home
            def export(page):
                home(page)
                open_setting(page, "Mes données")
                with page.expect_download() as download:
                    page.click("text=Exporter mes données")
                assert re.fullmatch(r"apnea-deck-\d{4}-\d\d-\d\d\.json", download.value.suggested_filename)
                return Path(download.value.path()).read_text()
            def choose(page, content):
                home(page)
                open_setting(page, "Mes données")
                page.set_input_files("#fic", {"name": "x.json", "mimeType": "application/json", "buffer": content.encode() if isinstance(content, str) else content})
                until(page, "() => document.querySelector('[role=status] p')")
                return page.locator("[role=status] p").first.inner_text()
            def erase(page):
                page.evaluate("""() => { addEventListener('pagehide', e => e.stopImmediatePropagation(), true); const d = JSON.parse(localStorage.getItem('bassin-2'));
                    for (const k of ['seances', 'biblio', 'bilans', 'modeles', 'cycles', 'reperes', 'cyclesmodeles']) d[k] = []; localStorage.setItem('bassin-2', JSON.stringify(d)) }""")

            a = phone()
            a.goto(url + "/#code=" + code)
            a.fill("input[type=password]", "a long password")
            a.click("button[type=submit]")
            a.wait_for_selector("#accueil")
            paste(a, """# Sent | 2031-05-06, 12:00-13:00, dynamique, 8 participants, 2 lignes d'eau, 25 m en 0:30, encadrant : Test
## Sets | 10
Calm
! Never alone
> 4 x 25 50 25 25 m inspirations 4 5 6 écart 0:20 préparation 0:30
## Static | 10
> 3 x 1:00 1:10 1:20 récup 0:30 binômes signal 0:15""")
            field(a, "#pli-sons label:text-is('Annonces vocales')").click()
            field(a, "#bips").select_option("10")
            a.click("text=Rendre publique")
            a.click("text=Visible par tous, sûr ?")
            action(a, "Enregistrer comme modèle")
            home(a)
            open_library(a)
            a.click("text=+ Nouvel exercice type")
            a.fill("#nm", "Mine")
            a.click("text=Enregistrer")
            a.click(".etoile >> nth=0")
            home(a)
            a.click("text=Nouveau cycle")
            a.fill("#cb", "Goal")
            a.click("text=Ajouter une séance")
            a.click(".pile button:has-text('Sent')")
            a.click("text=Enregistrer comme cycle modèle")
            home(a)
            a.locator(".ligne > button", has_text="Sent").click()
            if a.locator("text=Caler le début").count():
                a.click("text=Caler le début")
            a.click("text=Démarrer la séance")
            a.click("text=Incident")
            a.click("text=Fermer")
            a.click(".bas button:first-child")
            a.click("text=Retour à la séance")
            a.click("text=Fin")
            a.click("text=Sûr ?")
            a.select_option("select >> nth=0", "modifie")
            a.fill("#rem", "Good")
            a.click("text=Enregistrer le bilan")
            sent(a)
            full = kept(a)
            assert all(len(items) == 1 for items in full.values())
            # The incident stays in the debrief: nothing in the session, which is public
            assert [x["n"] for x in full["bilans"][0]["inc"]] == ["Sets"] and "inc" not in full["seances"][0]
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "/api/public") as answer:
                public = answer.read().decode()
            assert "Sent" in public and '"inc"' not in public and "bilans" not in public
            content = export(a)
            data = json.loads(content)
            assert data["app"] == "apnea-deck" and data["format"] == 1 and set(data) == {"app", "format", "date", *KINDS}
            assert "secretname" not in content and "password" not in content and "public" not in data["seances"][0]

            # The same file changes nothing
            assert choose(a, content) == "0 nouveaux, 7 identiques, 0 ajoutés en copie"
            assert "Rien n'est écrasé." in a.inner_text("[role=status]") and not a.locator("[role=status] button").count()

            # Everything erased, also on the server, then brought back
            erase(a)
            ready(a, url)
            sent(a)
            assert choose(a, content) == "7 nouveaux, 0 identiques, 0 ajoutés en copie"
            assert kept(a)["seances"] == [], "Nothing before the confirmation"
            a.click("text=Importer >> nth=-1")
            sent(a)
            ready(a, url)
            sent(a)
            back = kept(a)
            assert back["seances"][0].pop("public", None) is None
            full["seances"][0].pop("public")
            def bare(x):
                if isinstance(x, dict):
                    return {k: bare(v) for k, v in x.items() if k != "id" and v not in (0, False, [], "")}
                return [bare(v) for v in x] if isinstance(x, list) else x
            assert bare(back) == bare(full), (bare(back), bare(full))
            assert all(back[kind][0]["id"] == full[kind][0]["id"] for kind in KINDS)

            # What differs arrives as a copy, once
            edit_row(a.locator(".ligne").first)
            a.fill("#ti", "Changed here")
            sent(a)
            assert choose(a, content) == "0 nouveaux, 6 identiques, 1 ajoutés en copie"
            a.click("text=Importer >> nth=-1")
            sent(a)
            assert [s["titre"] for s in db(a)["seances"]] == ["Changed here", "Sent (importée)"]
            assert choose(a, content) == "0 nouveaux, 7 identiques, 0 ajoutés en copie", "Copies are recognised"

            # Files that are refused, as a whole
            broken = lambda f: (lambda d: (f(d), json.dumps(d))[1])(json.loads(content))
            before = kept(a)
            foreign = "Ce fichier ne vient pas d'Apnea Deck ou est abîmé."
            for bad in ("", "{", "null", "[]", "{}", b"\xff\x00", content[:-9], broken(lambda d: d.update(app="other")), broken(lambda d: d.update(seances="x")),
                        broken(lambda d: d["seances"].append({"id": "b"})), broken(lambda d: d["seances"][0].update(id="../x")), broken(lambda d: d["seances"][0]["ex"][0].update(min="<b>")),
                        broken(lambda d: d["seances"][0]["ex"][0]["ch"].update(avant=601)), broken(lambda d: d["seances"][0]["ex"][0]["ch"].update(avant="<b>")),
                        broken(lambda d: d["cycles"][0].update(seances=[{"s": {}}])), broken(lambda d: d["bilans"][0].update(t0="x")), broken(lambda d: d["seances"][0].update(niv=["<b>"]))):
                assert choose(a, bad) == foreign, bad
            assert "plus récente" in choose(a, broken(lambda d: d.update(format=2)))
            many = broken(lambda d: d.update(seances=[{**d["seances"][0], "id": f"m{i}"} for i in range(3100)]))
            assert choose(a, many).startswith("3100 nouveaux")
            a.click("text=Importer >> nth=-1")
            assert "Trop de données" in a.inner_text("[role=status]")
            assert kept(a) == before
            # Hostile text stays text
            hostile = broken(lambda d: (d["seances"][0].update(id="evil", titre="<img src=x onerror=alert(1)>", public=True), d["biblio"][0].update(id="evil", commun=True)))
            choose(a, hostile)
            a.click("text=Importer >> nth=-1")
            sent(a)
            evil = [s for s in db(a)["seances"] if s["id"] == "evil"][0]
            assert "public" not in evil and not a.locator("img").count() and not any("commun" in e for e in db(a)["biblio"])

            # From a phone without an account and without a network, in English, then to an account
            b = phone()
            ready(b, url)
            b.context.set_offline(True)
            assert choose(b, content).startswith("7 nouveaux")
            b.click("text=Importer >> nth=-1")
            b.wait_for_selector("#accueil")
            assert [len(items) for items in kept(b).values()] == [1] * 7
            b.context.set_offline(False)
            ready(b, url)
            b.click("text=Créer un compte")
            b.fill("#nom", "bob")
            b.fill("#mdp-password", "a long password")
            b.fill("#mdp-encore", "a long password")
            b.click("button[type=submit]")
            b.wait_for_selector("#accueil")
            sent(b)
            assert [len(items) for items in kept(b).values()] == [1] * 7 and db(b)["compte"]["name"] == "bob"

            # Imported offline while another phone had changed the same session: both are kept
            c = phone()
            ready(c, url)
            assert choose(c, content).startswith("7 nouveaux")
            c.click("text=Importer >> nth=-1")
            edit_row(b.locator(".ligne").first)
            b.fill("#ti", "Changed by b")
            sent(b)
            c.click("text=Se connecter")
            c.fill("#nom", "bob")
            c.fill("input[type=password]", "a long password")
            c.click("button[type=submit]")
            c.wait_for_selector("#accueil")
            sent(c)
            assert sorted(s["titre"] for s in db(c)["seances"]) == ["Changed by b", "Sent (importée)"], db(c)["seances"]
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def instructions():
    """Instructions and safety instructions have their own fields, without a mark to type."""
    url = "http://localhost:8790"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8790"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors)
            page.goto(url)
            paste(page, """# Fields | 12:00-13:00, dynamique
## Swim | 10
! Never alone
4 x 25 m
!Stay close
Easy pace
## Plain | 5
Rest""")
            lines = lambda i=0: page.evaluate("i => JSON.parse(localStorage.getItem('bassin-2')).seances.at(-1).ex[i].lignes", i)
            edit = lambda name="Swim": page.locator(".carte", has_text=name).locator(".ouvre").click()
            save = lambda: page.click("button:text-is('Enregistrer')")
            fields = lambda: (page.get_by_label("Consignes, une par ligne").input_value(), page.get_by_label("Consignes de sécurité, une par ligne").input_value())
            original = ["! Never alone", "4 x 25 m", "!Stay close", "Easy pace"]
            assert lines() == original

            # Both kinds are split, and saving without a change keeps the lines and their order
            edit()
            assert fields() == ("4 x 25 m\nEasy pace", "Never alone\nStay close")
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + "/instructions.png")
            save()
            assert lines() == original

            # A safety line needs no mark. Typed out of habit, the mark is understood in both fields, and never doubled
            edit()
            page.fill("#li", "4 x 50 m\n\n! Watch the diver\n!")
            page.fill("#ls", "Never alone\n  ! Stay close \n\n!")
            save()
            assert lines() == ["4 x 50 m", "! Watch the diver", "! Never alone", "! Stay close"]
            edit()
            assert fields() == ("4 x 50 m", "Watch the diver\nNever alone\nStay close")
            step_back(page)
            edit("Plain")
            assert fields() == ("Rest", "")
            page.fill("#ls", "Hold the edge")
            save()
            assert lines(1) == ["Rest", "! Hold the edge"]

            # The pasted format does not change, and the timer shows the safety lines in red
            action(page, "Copier le texte")
            assert "4 x 50 m\n! Watch the diver\n! Never alone\n! Stay close" in page.input_value("#tx")
            step_back(page)
            step_back(page)
            choose(page, "#langue", "en")
            edit_row(page.locator(".ligne").first)
            page.locator(".carte", has_text="Swim").locator(".ouvre").click()
            assert page.get_by_label("Instructions, one per line", exact=True).input_value() == "4 x 50 m"
            assert page.get_by_label("Safety instructions, one per line").input_value() == "Watch the diver\nNever alone\nStay close"
            step_back(page)
            step_back(page)
            choose(page, "#langue", "fr")
            edit_row(page.locator(".ligne").first)
            launch(page)
            assert page.locator(".corps li.s").all_inner_texts() == ["Watch the diver", "Never alone", "Stay close"]
            assert page.locator(".corps li:not(.s)").first.inner_text() == "4 x 50 m"
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def get_ready():
    """Who the beeps are for, and the time to get ready before the first start."""
    url = "http://localhost:8791"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8791"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors, clock=True)
            page.goto(url)
            lines = ["3 départ 1:00 récup 0:30 préparation 0:30", "2 x 25 50 m départ 1:00 préparation 0:10", "2 x 25 m inspirations 4 écart 0:10 préparation 0:10",
                     "2 x 1:00 récup 0:20 signal 0:15 préparation 0:10", "2 x 0:20 inspirations 4 préparation 0:10", "2 x 1:00 récup 0:20 binômes préparation 0:10",
                     "libre signal 0:15 préparation 10:00", "1 x 40 m préparation 0:45", "pause 5:00"]
            source = "# Ready | 12:00-13:00, dynamique, 2 participants, 1 ligne d'eau, 25 m en 0:25\n" + "\n".join(f"## E{i} | 20\n> {x}" for i, x in enumerate(lines))
            paste(page, source)
            db = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            ch = lambda i=0: db()["seances"][-1]["ex"][i]["ch"]
            text = lambda: page.inner_text("#app")
            skip = lambda s: page.clock.run_for(int(s * 1000))
            beeps = lambda: page.evaluate("beeps")
            edit = lambda i: page.locator(".carte", has_text=f"E{i}").locator(".ouvre").click()
            save = lambda: page.click("button:text-is('Enregistrer')")
            assert [ch(i).get("avant") for i in range(9)] == [30, 10, 10, 10, 10, 10, 600, 45, None]
            action(page, "Copier le texte")
            assert page.input_value("#tx") == source
            step_back(page)
            show_print(page)
            assert "puis 0:30 de récupération, préparation 0:30" in page.inner_text("#fiche")
            step_back(page)

            # In the form: the sentence follows the start rule
            only = "Le bip ne concerne que le premier nageur. Les suivants partent "
            regular, sign = only + "selon la consigne de l'encadrant.", only + "après le signe OK du précédent, jamais au bip."
            gap = lambda s: only + f"avec {s} s d'écart, sans bip."
            edit(1)
            assert page.inner_text("#qui") == sign and page.input_value("#avant") == "10"
            page.select_option("#su", "ecart")
            assert page.inner_text("#qui") == gap(30)
            page.click("[aria-label='Ajouter 5 secondes : Avec un écart de']")
            assert page.inner_text("#qui") == gap(35)
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + "/ready-form.png", full_page=True)
            page.select_option("#ty", "departs")
            assert page.inner_text("#qui") == regular
            page.select_option("#ty", "series")
            assert page.locator("#qui").count() == 0 and page.locator("#avant").count() == 1
            for kind in ("pause", ""):
                page.select_option("#ty", kind)
                assert page.locator("#avant").count() == 0, "No delay before a countdown"
            step_back(page)

            # The delay: a choice, or another value, and it counts in the durations
            edit(3)
            assert "Durée estimée : 2:30" in text(), text()
            page.select_option("#avant", "autre")
            other = "[aria-label='Autre durée'] input"
            for bad, message in (("10:01", "Indiquez une durée de 10 minutes au plus."), ("x", "Autre durée : écrivez le temps comme 1:30.")):
                page.fill(other, bad)
                save()
                assert message in text()
            page.fill(other, "10:00")
            page.click("[aria-label='Ajouter 5 secondes : Autre durée']")
            assert page.input_value(other) == "10:00"
            page.fill("#mi", "5")
            save()
            assert page.input_value("#mi") == "13", "Ten minutes, and the sets"
            page.select_option("#avant", "0")
            page.fill("#mi", "20")
            save()
            assert "avant" not in ch(3)

            # The duration of the exercise follows, and the total of the session with it
            total = lambda: int(re.search(r"exercices : (\d+) min", text()).group(1))
            minutes = lambda: page.input_value("#mi")
            before = total()
            edit(3)
            assert minutes() == "20" and not page.is_visible("#compte"), "Opening the form changes nothing"
            for choice, expected in (("30", "21"), ("60", "21"), ("120", "22"), ("0", "20"), ("autre", "21")):
                page.select_option("#avant", choice)
                assert minutes() == expected and page.is_visible("#compte") == (choice != "0"), (choice, minutes())
            page.fill(other, "3:20")
            assert minutes() == "24" and "Exercice 2:20, mise en place 0:00, préparation 3:20" in text(), text()
            page.fill(other, "x")
            assert minutes() == "24"
            page.select_option("#ty", "pause")
            assert minutes() == "20", "No such time before a countdown"
            page.select_option("#ty", "series")
            page.select_option("#avant", "120")
            page.fill("#mi", "30")
            page.select_option("#avant", "60")
            assert minutes() == "29", "A duration typed by hand is kept, and follows as well"
            page.select_option("#avant", "10")
            save()
            assert ch(3)["avant"] == 10 and total() == before + 9
            edit(3)
            assert minutes() == "29", "Not added twice"
            page.fill("#mi", "20")
            save()
            edit(7)
            assert page.input_value("#avant") == "autre" and page.input_value(other) == "0:45"
            step_back(page)
            field(page, "#pli-sons label:text-is('Annonces vocales')").click()
            launch(page)
            page.evaluate("said.splice(0)")
            said = lambda: [w for w in page.evaluate("said.splice(0)") if w != "-"]
            phase, clock = lambda: page.inner_text("#phase"), lambda: page.inner_text("#temps")
            def step():
                page.locator(".bas .fort").click()
                if page.locator(".bas .fort", has_text="sûr").count():
                    page.locator(".bas .fort").click()

            # Regular starts: get ready, three short beeps, then the start beep and the whole first interval
            assert regular in text() and phase() == "Préparez-vous" and clock() == "0:30"
            assert page.inner_text("#suite") == "Ensuite : départ 1, 1:00" and page.inner_text("#saut") == "Démarrer sans attendre"
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + "/ready-live.png", full_page=True)
            page.click("#go")
            skip(20)
            assert beeps() == 0 and page.inner_text("#go") == "Pause"
            page.click("#go")
            skip(60)
            assert phase() == "Préparez-vous" and beeps() == 0, "Paused"
            # A reload comes back paused, at the same place
            page.reload()
            page.wait_for_selector("#go")
            assert phase() == "Préparez-vous" and clock() in ("0:10", "0:11"), clock()
            page.click("#go")
            skip(9.9)
            assert said() == [] and beeps() == 3 and phase() == "Préparez-vous"
            skip(1)
            assert beeps() == 4 and "1 sur 3" in phase() and clock() in ("0:59", "1:00"), clock()
            # Too late for "start without waiting": the set is not skipped
            page.click("#saut")
            assert "1 sur 3" in phase()
            skip(1)
            assert said() == ["fr: Premier nageur, série 1"]
            # After a pause: no new delay
            page.click("#go")
            page.click("#go")
            assert "1 sur 3" in phase()
            # An incident stops the preparation as well, and "Start again" has it again
            skip(240)
            assert page.inner_text("#go") == "Recommencer"
            page.click("#go")
            assert phase() == "Préparez-vous" and page.inner_text("#go") == "Pause"
            skip(5)
            page.click("text=Incident")
            skip(60)
            page.click("text=Fermer")
            assert phase() == "Préparez-vous" and page.inner_text("#go") == "Démarrer"

            # Without waiting, running or not, with one tap or two
            page.evaluate("beeps = 0; said.splice(0)")
            page.click("#saut")
            page.click("#saut")
            assert "1 sur 3" in phase() and beeps() == 1
            skip(1)
            assert said() == ["fr: Premier nageur, série 1"]

            # Every other timer starts by itself after the delay
            expected = [("apnée, 25 m", sign, "Apnée, 25 m"), ("apnée, 25 m", gap(10), "Apnée, 25 m"), ("apnée, 1:00", "", "Apnée\n1 sur 2"), ("apnée, 0:20", "", "Apnée\n1 sur 2"),
                        ("apnée A, 1:00", "", "Apnée A"), ("Chrono libre", "", "Chrono libre"), ("apnée, 40 m", sign, "Apnée, 40 m")]
            for i, (after, sentence, first) in enumerate(expected, 1):
                step()
                assert phase() == "Préparez-vous" and page.inner_text("#suite").endswith(after), page.inner_text("#suite")
                assert (sentence or only) in text() if sentence else only not in text()
                page.evaluate("beeps = 0; said.splice(0)")
                page.click("#go")
                skip(ch(i)["avant"] + 1)
                assert phase().startswith(first) and beeps() == 4, (i, phase(), beeps())
                said_now = said()
                assert i != 1 or said_now == [], "Waiting for the OK sign: never told to go"
                if i == 6:
                    skip(15)
                    assert beeps() == 5 and page.inner_text("#saut") == "Remettre à zéro"
                    page.click("#saut")
                    assert phase() == "Préparez-vous" and page.inner_text("#go") == "Démarrer"
            step()
            assert clock() == "5:00" and only not in text()

            # English
            page.click("text=Fin")
            page.click("text=Sûr ?")
            page.click("text=Terminer sans bilan")
            page.click("text=Incident non gardé, sûr ?")
            choose(page, "#langue", "en")
            paste_page(page)
            for bad in ("pause 5:00 ready 0:10", "free ready 0:00", "free ready 10:01", "free ready x"):
                page.fill("#imp", f"# Bad | 20:00-21:00\n## Step | 5\n> {bad}")
                page.click("button:text-is('Add')")
                assert "Timer not understood" in text(), bad
            english = "# English | 20:00-21:00, dynamic\n## Sets | 9\n> 2 x 50 m starts 2:00 gap 0:30 ready 0:20"
            page.fill("#imp", english)
            page.click("button:text-is('Add')")
            action(page, "Copy the text")
            assert page.input_value("#tx") == english
            step_back(page)
            view(page)
            page.click("text=Start the session")
            assert "The beep is only for the first diver. The others start 30 s apart, without a beep." in text()
            assert phase() == "Get ready" and page.inner_text("#saut") == "Start without waiting"
            assert "Safety by the previous diver, 30 s between divers." in text()
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def setup_time():
    """The setup counts in every exercise and in the total. What was saved before this rule is converted once."""
    url = "http://localhost:8792"
    sets = {"t": "series", "n": 2, "durs": [300], "repos": [575], "bin": False, "sig": 0}  # 19:35, so 21:35 with the setup
    step = lambda name, kind, minutes, timer=None: {"id": name.lower(), "nom": name, "cat": kind, "min": minutes, "lignes": [], "ch": timer}
    steps = lambda: [step("Intro", "Autre", 5), step("Timer", "Statique", 22, sets), step("Plain", "Statique", 10), step("Rest", "Récupération", 5, {"t": "pause", "dur": 300})]
    session = lambda key, **o: {"id": key, "titre": key, "disc": "statique", "enc": "", "note": "", "debut": "12:00", "fin": "13:00", "ex": steps(), **o}
    debrief = {"id": "old-debrief", "titre": "Old debrief", "disc": "statique", "enc": "", "t0": 1767265200000, "fin": 1767268800000, "k": 1, "note": "",
               "et": [{**step("Plain", "Statique", 10), "st": "fait", "pd": 1767265200000, "pf": 1767265800000, "pmin": 10, "rd": 1767265200000, "rf": 1767265920000}]}
    old = {"seances": [session("todo"), session("done", date="2026-12-01", faite="2026-12-01"), session("five", prep=5)], "modeles": [session("template")],
           "biblio": [{**step("Mine", "Statique", 22, sets), "pour": "statique"}, {**step("Short", "Statique", 10), "pour": "statique"}], "bilans": [debrief], "cycles": []}
    minutes = lambda items, key: [e["min"] for e in next(x for x in items if x["id"] == key)["ex"]]
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8792"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            db = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            row2 = lambda page, name: page.locator(".ligne", has=page.locator(f"button:has-text('{name}')")).inner_text()
            shot = lambda page, name: os.environ.get("SHOTS") and page.screenshot(path=f"{os.environ['SHOTS']}/setup-{name}.png", full_page=True)

            # Offline, with data of an earlier version
            page = local_page(browser, errors, clock=True)
            page.clock.set_system_time("2027-01-01T11:00:00Z")
            page.goto(url)
            running = {**session("running"), "src": "todo", "vue": "live", "t0": 1767265200000, "fin": 1767268800000, "k": 0,
                       "et": [{**e, "st": "avenir" if i else "cours", "pd": 1, "pf": 2, "pmin": e["min"], "rd": None if i else 1767265200000, "rf": None} for i, e in enumerate(steps())]}
            del running["ex"]
            page.evaluate("d => localStorage.setItem('bassin-2', JSON.stringify(d))", {**old, "cours": running, "moi": "", "sync": {}})
            for _ in range(2):  # The second time changes nothing
                page.reload()
                found = db(page)
                for key in ("todo", "template"):
                    items = found["seances"] + found["modeles"]
                    assert minutes(items, key) == [5, 20, 10, 5], minutes(items, key)
                assert minutes(found["seances"], "five") == [5, 22, 10, 5], "22 minutes do not cover 19:35 and 5 minutes of setup"
                assert next(x for x in found["seances"] if x["id"] == "done") == old["seances"][1] and found["bilans"] == old["bilans"]
                assert [e["min"] for e in found["cours"]["et"]] == [5, 22, 10, 5], "The session in progress does not change"
                assert [e["min"] for e in found["biblio"]] == [20, 10]
            page.evaluate("() => { const d = JSON.parse(localStorage.getItem('bassin-2')); d.cours = null; localStorage.setItem('bassin-2', JSON.stringify(d)) }")
            page.reload()

            text = lambda: page.inner_text("#app")
            row = lambda name: page.locator(".ligne", has=page.locator(f"button:has-text('{name}')"))
            total = lambda: int(re.search(r"exercices : (\d+) min", text()).group(1))
            card = lambda name: page.locator(".carte", has=page.locator(f".ouvre:text-is('{name}')"))
            cards = lambda: [re.sub(r" min.*", "", x) for x in page.locator(".exo > div > div:not(.estime) > small").all_inner_texts()]
            back = lambda: step_back(page)
            last = lambda: db(page)["seances"][-1]
            page.click("#faites > summary")
            edit_row(row("done"))
            assert total() == 42, "Nothing is added to a session already done"
            go_home(page)

            # Session page and exercise form
            edit_row(row("todo"))
            assert cards() == ["5", "22", "12", "5"] and total() == 44
            assert "22 min (exercice 20, mise en place 2), Statique, avec chrono" in card("Timer").inner_text()
            assert card("Intro").locator("small").first.inner_text() == "5 min, Autre"
            assert "Durée estimée : 21:35" in card("Timer").inner_text() and "Utiliser cette durée" not in card("Timer").inner_text()
            field(page, "#pr").fill("4")
            assert cards() == ["5", "24", "14", "5"] and total() == 48, "Follows while typing"
            field(page, "#pr").fill("0")
            assert cards() == ["5", "20", "10", "5"] and "mise en place" not in card("Plain").inner_text()
            field(page, "#pr").fill("2")
            card("Plain").locator(".ouvre").click()
            assert page.input_value("#me") == "" and "Sans la mise en place, ajoutée par l'application." in text()
            shot(page, "form")
            save = lambda: page.click("button:text-is('Enregistrer')")
            for bad in ("31", "-1", "1.5"):
                page.fill("#me", bad)
                save()
                assert "Mise en place : indiquez un nombre entre 0 et 30." in text(), bad
            page.fill("#me", "5")
            save()
            assert cards() == ["5", "22", "15", "5"]
            action(page, "Copier le texte")
            assert "## Plain | 10 | mise en place 5\n" in page.input_value("#tx") and "## Timer | 20\n" not in page.input_value("#tx"), "Timer is not a name that gives its type"
            copied = page.input_value("#tx")
            back()
            card("Plain").locator(".ouvre").click()
            page.select_option("#ca", "Autre")
            save()
            assert cards()[2] == "15", "Its own value goes before the type"
            card("Plain").locator(".ouvre").click()
            page.fill("#me", "")
            save()
            assert cards()[2] == "10" and "mep" not in db(page)["seances"][0]["ex"][2]
            card("Timer").locator(".ouvre").click()
            page.fill("#mi", "10")
            assert "Plus long que la durée prévue." in text()
            page.click("text=Utiliser cette durée")
            assert page.input_value("#mi") == "20", "The exercise alone"
            page.select_option("#avant", "120")
            assert page.input_value("#mi") == "22" and "Durée estimée : 23:35" in text() and "Utiliser cette durée" not in text()
            page.select_option("#avant", "0")
            save()
            assert cards()[1] == "22"
            back()

            # The text, in both languages
            paste(page, copied)
            assert cards() == ["5", "22", "15", "5"], cards()
            back()
            paste(page, "# Text | 12:00-13:00, static\n## Static | 10 | setup 5\n## Static 2 | 10 | setup 99\n## Recovery | 5\n## Recovery 2 | 5 | setup 1")
            assert cards() == ["15", "12", "5", "6"], cards()

            # The frame of the time slot
            frame = lambda: page.evaluate("[document.getElementById('marge').className, getComputedStyle(document.getElementById('marge')).borderTopWidth]")
            for end, margin, name in (("12:48", "10 min de marge", ""), ("12:47", "9 min de marge", "alerte"), ("12:38", "Tout rentre juste", "alerte"), ("12:37", "1 min de trop", "trop")):
                page.fill("#fi", end)
                assert margin in page.inner_text("#marge") and frame() == [name, "3px"], (end, frame())
                shot(page, "frame-" + (name or "plain"))
            page.fill("#fi", "12:30")
            page.click("text=Ajuster au créneau")
            assert total() == 30 and [e.get("mep") for e in last()["ex"]] == [5, None, None, 1], "The setup is never shortened"

            # Copies
            action(page, "Enregistrer comme modèle")
            assert [e.get("mep") for e in db(page)["modeles"][-1]["ex"]] == [5, None, None, 1] and total() == 30
            page.click("text=Créer une séance")
            assert total() == 30
            action(page, "Dupliquer")
            assert total() == 30
            page.click("text=+ Exercice type")
            assert "22 min (exercice 20, mise en place 2)" in page.locator(".pile button", has_text="Mine").inner_text()
            page.locator(".pile button", has_text="Mine").click()
            assert total() == 52
            back()

            # Provided content: the templates still fit their 90 minutes
            open_templates(page)
            assert "Dynamique, 90 min d'exercices" in text() and "Statique, 87 min d'exercices" in text(), text()
            page.locator(".pile button", has_text="90 min d'exercices").first.click()
            page.click("text=Créer une séance")
            assert total() == 90 and "Plus long" not in text()
            back()

            # A session done before: its copy is converted, and so is the session itself once it has to be done again
            page.evaluate("document.getElementById('faites').open = true")
            edit_row(row("done"))
            assert total() == 42 and page.locator("#me").count() == 0
            action(page, "Copier le texte")
            assert "## Timer | 20 | mise en place 2\n" in page.input_value("#tx")
            back()
            action(page, "Dupliquer")
            assert total() == 44
            back()
            page.evaluate("document.getElementById('faites').open = true")
            edit_row(page.locator("#faites .ligne").first)
            page.click("text=Remettre à faire")
            back()
            assert minutes(db(page)["seances"], "done") == [5, 20, 10, 5]

            # Sheet, times, session in progress
            go_home(page)
            row("five").locator("button").first.click()
            page.fill("#pd", "12:00")
            line = page.locator("#horaire > div").nth(1).inner_text()
            assert line.startswith("12:05") and "exercice 22, mise en place 5" in line and line.endswith("27 min"), line
            show_print(page)
            sheet = page.inner_text("#fiche")
            assert "12:05 - 12:32" in sheet and "27’" in sheet and "52’" in sheet, sheet
            printed = pdf_pages(download(page, "Télécharger en PDF").path())[0]
            assert "12:05 - 12:32" in printed and "27’" in printed and "52’" in printed, printed
            word = zipfile.ZipFile(download(page, "Télécharger en Word").path()).read("word/document.xml").decode()
            assert "12:05 - 12:32" in word and "27’" in word and "52’" in word
            back()
            page.clock.set_system_time("2027-01-01T12:00:00Z")
            page.click("text=Démarrer la séance")
            assert [e["min"] for e in db(page)["cours"]["et"]] == [5, 27, 15, 5]
            assert "Pile à l'heure. Fin estimée 12:52" in page.inner_text("#ecart"), page.inner_text("#ecart")
            page.click("text=Programme")
            assert "27 min" in text()
            page.click("text=+ Ajouter un exercice après celui-ci")
            page.locator(".pile button", has_text="Short").click()
            assert db(page)["cours"]["et"][1]["min"] == 15
            page.click("button:text-is('Retour à la séance')")
            for wait in (5, 15, 27, 15):
                page.clock.fast_forward(wait * 60000)
                page.click("text=Étape suivante")
            page.clock.fast_forward(5 * 60000)
            page.click("text=Terminer")
            assert "Prévu 27 min" in text()
            page.click("text=Enregistrer le bilan")
            page.click("#bilans > summary")
            page.locator("#bilans button", has_text="five").click()
            page.click("text=En faire une nouvelle séance")
            assert [e["min"] for e in last()["ex"]] == [5, 10, 22, 10, 5] and last()["prep"] == 5 and total() == 67, last()
            back()
            page.locator("#bilans button", has_text="Old debrief").click()
            page.click("text=En faire une nouvelle séance")
            assert [e["min"] for e in last()["ex"]] == [10] and total() == 12, "12 minutes were spent, setup included"
            back()

            # Export and import: a file of an earlier version is the same as what was converted here
            other = local_page(browser, errors)
            other.goto(url)
            file = lambda items: {"name": "old.json", "mimeType": "application/json", "buffer": json.dumps({"app": "apnea-deck", "format": 1, **items}).encode()}
            open_setting(other, "Mes données")
            other.set_input_files("#fic", file(old))
            other.click("button:text-is('Importer')")
            assert minutes(db(other)["seances"], "todo") == [5, 20, 10, 5] and minutes(db(other)["seances"], "done") == [5, 22, 10, 5]
            open_setting(other, "Mes données")
            other.set_input_files("#fic", file(old))
            other.wait_for_selector("text=0 nouveaux, 7 identiques, 0 ajoutés en copie")
            exported = json.loads(Path(download(other, "Exporter mes données").path()).read_text())
            other.set_input_files("#fic", file(exported))
            other.wait_for_selector("text=0 nouveaux, 7 identiques, 0 ajoutés en copie")

            # Public sessions and shared templates, made before or after this rule, in English and on a dark screen
            other.evaluate("""([s, g]) => { localStorage.setItem("bassin-publiques", JSON.stringify(s)); localStorage.setItem("bassin-communs", JSON.stringify(g)); localStorage.setItem("bassin-affichage", "sombre");
                const d = JSON.parse(localStorage.getItem("bassin-2")); d.lang = "en"; localStorage.setItem("bassin-2", JSON.stringify(d)) }""",
                [[{"by": "a", "session": session("before")}, {"by": "a", "session": {**session("after", prep=4), "net": 1}}], {"items": [{"kind": "modeles", "item": session("offered")}, {"kind": "biblio", "item": {**step("Given", "Statique", 22, sets), "pour": "statique"}}, {"kind": "biblio", "item": {**step("Kept", "Statique", 22, sets), "pour": "statique", "net": 1, "mep": 3}}]}])
            other.reload()
            open_public(other)
            assert "44 min of exercises" in row2(other, "before") and "50 min of exercises" in row2(other, "after")
            other.click(".ligne button:has-text('after')")
            assert "26 min (exercise 22, setup 4), Static" in other.inner_text("#app")
            step_back(other)
            open_library(other)
            assert "22 min (exercise 20, setup 2)" in other.locator(".pile button", has_text="Given").inner_text() and "25 min (exercise 22, setup 3)" in other.locator(".pile button", has_text="Kept").inner_text()
            other.click("text=+ New saved exercise")
            assert "Without the setup, which the app adds." in other.inner_text("#app") and "Empty: the value of the session, or 0 for “Other” and “Recovery”." in other.inner_text("#app")
            other.fill("#nm", "New")
            other.fill("#mi", "22")
            other.select_option("#ca", "Statique")
            other.click("button:text-is('Save')")
            assert (db(other)["biblio"][-1]["min"], db(other)["biblio"][-1]["net"]) == (22, 1), "A new exercise is not converted"
            step_back(other)
            edit_row(other.locator(".ligne", has_text="todo"))
            for end, color in (("12:50", "rgb(255, 212, 0)"), ("12:30", "rgb(168, 13, 38)")):
                other.fill("#fi", end)
                assert other.evaluate("getComputedStyle(document.getElementById('marge')).backgroundColor") == color
                shot(other, "dark-" + end[3:])

            # Two phones and a server that still has the old version
            def phone():
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block").new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page
            a, b = phone(), phone()
            ready(a, url)
            put = """async items => { for (const [k, x] of items) { const r = await fetch("/api/" + k, {method: "PUT", body: JSON.stringify(x), headers: {"X-Apnea-Deck": "1", "X-Apnea-Deck-Account": "", "Content-Type": "application/json"}}); if (!r.ok) throw r.status } }"""
            a.evaluate(put, [["seances/todo", old["seances"][0]], ["biblio/mine", old["biblio"][0]]])
            online = lambda: a.evaluate("fetch('/api').then(r => r.json())")
            for page_ in (a, b):
                ready(page_, url)
                sent(page_)
                assert minutes(db(page_)["seances"], "todo") == [5, 20, 10, 5]
            assert online()["seances"] == old["seances"][:1], "The conversion alone sends nothing"
            # What an earlier version of the app left on the second phone, with the old text as its last exchange
            b.evaluate("""s => { const d = JSON.parse(localStorage.getItem("bassin-2")); d.seances = [s]; d.sync["seances/todo"] = JSON.stringify(s); localStorage.setItem("bassin-2", JSON.stringify(d)) }""", old["seances"][0])
            edit_row(a.locator(".ligne").first)
            a.fill("#ti", "Changed")
            sent(a)
            ready(b, url)
            sent(b)
            assert db(b)["seances"] == online()["seances"] and online()["seances"][0]["titre"] == "Changed", "The change of the first phone is not lost"
            assert minutes(online()["seances"], "todo") == [5, 20, 10, 5], "Converted only once"

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def demo():
    """The page made for GitHub Pages, served as static files under /apnea-deck/."""
    root = SERVER.parent.parent
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        subprocess.run([sys.executable, str(root / "demo" / "build.py"), folder + "/apnea-deck"], check=True)
        subprocess.run([sys.executable, str(root / "demo" / "build.py"), folder + "/apnea-deck/preview", "--preview"], check=True)
        server = subprocess.Popen([sys.executable, "-m", "http.server", "8790", "--bind", "127.0.0.1", "--directory", folder], stderr=subprocess.DEVNULL)
        url = "http://localhost:8790/apnea-deck/"
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for _ in range(300):
                try:
                    opener.open(url, timeout=5).close()
                    break
                except OSError:
                    time.sleep(0.1)
            browser = p.chromium.launch(args=["--no-proxy-server"])

            def visit(moment, timezone="Europe/Paris"):
                """Opens the demo at this moment, on a phone in French."""
                context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", timezone_id=timezone, service_workers="block", accept_downloads=True)
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.on("request", lambda r: requests.append(r.url))
                page.set_default_timeout(8000)
                page.clock.install(time=moment)
                page.goto(url)
                return page

            # Each demo has its own icons, at its own path
            for path in ("/apnea-deck/", "/apnea-deck/preview/"):
                site = Path(folder + path)
                icons = [icon["src"] for icon in json.loads((site / "manifest.webmanifest").read_text())["icons"]]
                assert len(icons) == 4 and f'rel="apple-touch-icon" href="{path}apple-touch-icon.png"' in (site / "index.html").read_text(encoding="utf-8")
                for icon in (*icons, path + "apple-touch-icon.png"):
                    assert icon.startswith(path) and Path(folder + icon).stat().st_size > 300, icon

            errors, requests = [], []
            data = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            instructor = lambda page: data(page)["moi"]

            def change(page, name="Changed"):
                open_settings(page).fill("#moi", name)
                page.press("#moi", "Tab")
                go_home(page)
                assert instructor(page) == name

            def at(page, moment):
                page.clock.set_system_time(moment)
                page.reload()

            # Examples, in English on a phone in French
            page = visit("2027-06-10T12:00:00+02:00")
            assert page.evaluate("document.documentElement.lang") == "en"
            banner = page.inner_text("#demo")
            assert "Demo. Your changes are erased every day at 1 am (Paris time). Do not enter names or health information. Never hold your breath in water without direct supervision." in banner
            home = page.inner_text("#app")
            assert "1 session done out of 3" in home and "Upcoming" in home and "Completed sessions (1)" in home
            assert "stay on this phone" in home and "anyone who has the address" not in home
            for missing in ("Connecting", "Sign in", "Public sessions", "Recently deleted"):
                assert missing not in home, missing
            before = data(page)
            assert [s["date"] for s in before["seances"]] == ["2027-06-03", "2027-06-13", "2027-06-20"]
            page.click("#bilans > summary")
            page.click("#bilans button:has-text('June 2027')")
            assert "3 breath-holds instead of 4, to keep time for feedback." in page.input_value("textarea >> nth=0")
            assert page.locator("text=Earlier versions").count() == 0
            step_back(page)
            page.click("button:has-text('Turns and hypercapnia')")
            show_print(page)
            with page.expect_download() as download:
                page.click("text=Download as PDF")
            assert "2027-06-13" in download.value.suggested_filename
            page.goto(url)
            choose(page, "#langue", "fr")
            assert "Jamais d'apnée dans l'eau sans surveillance directe." in page.inner_text("#demo")

            # By hand, after a confirmation
            page.evaluate("localStorage.setItem('other', '1')")
            choose(page, "#vue", "sombre")
            change(page)
            page.click("text=Réinitialiser la démo")
            assert instructor(page) == "Changed"
            page.click("text=Effacer vos changements, sûr ?")
            assert instructor(page) == "Demo instructor" and "Reset demo" in page.inner_text("#demo")
            assert page.evaluate("[localStorage.getItem('other'), localStorage.getItem('bassin-affichage')]") == ["1", None]
            assert open_settings(page).input_value("#vue") == "auto"
            page.context.close()

            # 1 am in Paris, in summer and in winter, on the nights when the clocks change, and from another time zone
            for zone, start, kept, erased in (
                ("Europe/Paris", "2027-07-01T20:00:00+02:00", "2027-07-02T00:59:00+02:00", "2027-07-02T01:00:30+02:00"),
                ("Europe/Paris", "2027-01-10T20:00:00+01:00", "2027-01-11T00:59:00+01:00", "2027-01-11T01:00:30+01:00"),
                ("America/Montreal", "2027-07-01T20:00:00+02:00", "2027-07-02T00:59:00+02:00", "2027-07-02T01:00:30+02:00"),
                ("Europe/Paris", "2027-03-28T01:30:00+01:00", "2027-03-28T03:30:00+02:00", "2027-03-29T01:00:30+02:00"),
                ("Europe/Paris", "2027-10-31T01:30:00+02:00", "2027-10-31T02:30:00+01:00", "2027-11-01T01:00:30+01:00"),
            ):
                page = visit(start, zone)
                change(page)
                at(page, kept)
                assert instructor(page) == "Changed", (zone, kept)
                at(page, erased)
                assert instructor(page) == "Demo instructor", (zone, erased)
                page.context.close()

            # Coming back to a page left open
            page = visit("2027-06-10T23:00:00+02:00")
            change(page)
            page.clock.set_system_time("2027-06-11T08:00:00+02:00")
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            assert instructor(page) == "Demo instructor"

            # Never during a session or an unfinished debrief
            page.clock.set_system_time("2027-06-11T23:50:00+02:00")
            change(page)
            page.click("button:has-text('Relaxation and static 2')")
            page.click("text=Start the session")
            # No server: the student display is only offered on this device
            page.click("text=Student display")
            assert not page.locator("text=On another screen").count()
            page.click("text=On this device")
            page.wait_for_selector("#scene .cadre")
            page.click("text=‹ Back")
            page.wait_for_selector("#live")
            at(page, "2027-06-12T01:10:00+02:00")
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            assert data(page)["cours"]["vue"] == "live" and data(page)["moi"] == "Changed"
            page.evaluate("""() => { const d = JSON.parse(localStorage.getItem("bassin-2")); d.cours.vue = "bilan"; localStorage.setItem("bassin-2", JSON.stringify(d)) }""")
            page.reload()
            assert data(page)["cours"] and data(page)["moi"] == "Changed"
            # ... unless it was left for more than 24 hours
            at(page, "2027-06-12T23:49:00+02:00")
            assert data(page)["cours"]
            at(page, "2027-06-12T23:51:00+02:00")
            assert data(page)["cours"] is None and instructor(page) == "Demo instructor"
            page.context.close()

            assert not errors, errors
            # Nothing but the page and its icons: no server, no other site
            assert {r for r in requests if not r.startswith("blob:")} <= {url, url + "icon.svg", url + "manifest.webmanifest", url + "sw.js"}, set(requests)

            # The preview of the next version is on the same site: each keeps its own data and its own offline copy
            context = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR")
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.set_default_timeout(8000)
            keys = lambda: page.evaluate("Object.fromEntries(Object.entries(localStorage))")
            warning = "Preview of a version in preparation. It may contain errors: do not use it for a real session."

            def offline_copy(name):
                page.evaluate("navigator.serviceWorker.ready.then(() => 1)")
                until(page, "() => caches.open('apnea-deck-%s-1').then(c => c.keys()).then(k => k.length === 3)" % name)

            page.goto(url)
            offline_copy("demo")
            assert warning not in page.inner_text("#demo")
            choose(page, "#vue", "sombre")
            change(page, "Kept")
            kept = keys()
            page.goto(url + "preview/")
            offline_copy("preview")
            banner = page.inner_text("#demo")
            assert warning in banner and "Never hold your breath in water without direct supervision." in banner
            assert open_settings(page).input_value("#vue") == "auto"
            go_home(page)
            choose(page, "#vue", "")
            choose(page, "#langue", "fr")
            assert "Essai d'une version en préparation. Elle peut contenir des erreurs : ne l'utilisez pas pour une vraie séance." in page.inner_text("#demo")
            page.click("text=Réinitialiser la démo")
            page.click("text=Effacer vos changements, sûr ?")
            after = keys()
            assert {k: v for k, v in after.items() if not k.startswith("preview-")} == kept
            assert json.loads(after["preview-bassin-2"])["moi"] == "Demo instructor"

            # Offline after the first visit
            server.kill()
            server.wait()
            page.reload()
            assert warning in page.inner_text("#demo")
            page.goto(url)
            assert "Reset demo" in page.inner_text("#demo") and warning not in page.inner_text("#demo")
            assert instructor(page) == "Kept"
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def live_screen():
    """Colours of the phases, earlier beep, and time left without a timer."""
    url = "http://localhost:8797"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8797"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors, clock=True, viewport={"width": 320, "height": 700})
            page.goto(url)
            db = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            skip = lambda s: page.clock.run_for(round(s * 1000))
            look = lambda: page.evaluate("() => { const c = document.getElementById('chrono'), s = getComputedStyle(c); return [s.backgroundColor, s.borderTopColor === 'rgb(255, 212, 0)'] }")
            fits = lambda: page.evaluate("document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('#chrono *, #duree, #duree *')].every(e => e.getBoundingClientRect().right <= innerWidth)")
            BLUE, GREEN, NEUTRAL = "rgb(11, 79, 179)", "rgb(11, 90, 43)", "rgb(223, 244, 249)"

            def beeps(seconds):
                """The seconds, rounded, at which the phone beeps."""
                heard, before = [], page.evaluate("beeps")
                for i in range(seconds * 2):
                    skip(.5)
                    now = page.evaluate("beeps")
                    heard += [i // 2] * (now - before)
                    before = now
                return heard

            def step():
                page.locator(".bas .fort").click()
                if page.locator(".bas .fort", has_text="sûr").count():
                    page.locator(".bas .fort").click()

            paste(page, """# Screen | 12:00-15:00, statique
## Sets | 10
> 2 x 0:30 récup 0:20
## Regular | 10
> 2 départ 0:20 récup 0:15
## Fixed | 10
> 2 x 25 m départ 0:20
## Breaths | 10
> 2 x 0:20 inspirations 4
## Buddies | 10
> 1 x 0:20 récup 0:20 binômes
## Short | 10
> 2 x 0:12 récup 0:12
## Signal | 10
> 1 x 0:30 signal 0:10
## Free | 10
> libre
## Ready | 10
> 1 x 0:20 préparation 0:20
## Pause | 10
> pause 0:20
## Game | 15 | mise en place 0
In pairs""")
            # The setting: 3 by default, nothing stored
            assert "bips" not in db()["seances"][-1] and page.input_value("#bips") == "3"
            field(page, "#bips").select_option("5")
            assert db()["seances"][-1]["bips"] == 5
            field(page, "#bips").select_option("3")
            assert "bips" not in db()["seances"][-1]
            field(page, "#bips").select_option("10")
            action(page, "Enregistrer comme modèle")
            assert db()["modeles"][-1]["bips"] == 10 and page.input_value("#bips") == "10"
            field(page, "#bips").select_option("5")
            assert db()["modeles"][-1]["bips"] == 5 and db()["seances"][-1]["bips"] == 10, "The copy does not touch the original"
            step_back(page)
            step_back(page)
            edit_row(page.locator(".ligne").last)
            launch(page)
            assert db()["cours"]["bips"] == 10

            # Sets: blue then green, the frame in the last 10 seconds, the colour kept when paused
            assert look() == [BLUE, False] and page.inner_text("#phase") == "Apnée\n1 sur 2" and fits()
            page.click("#go")
            assert beeps(19) == [] and look() == [BLUE, False]
            skip(1.2)
            assert look() == [BLUE, True] and page.evaluate("beeps") == 1
            page.click("#go")
            assert look() == [BLUE, False], "Paused"
            page.click("#go")
            assert len(beeps(10)) == 4, "3, 2, 1, then the end"
            assert look() == [GREEN, False] and page.inner_text("#phase") == "Récupération\n1 sur 2" and fits()
            skip(11)
            assert look() == [GREEN, True] and fits()
            # A reload keeps the setting
            page.reload()
            assert look() == [GREEN, False] and db()["cours"]["bips"] == 10

            # Regular starts: never green before the real recovery
            step()
            page.click("#go")
            skip(1)
            assert look() == [NEUTRAL, False]
            skip(20)
            assert look() == [NEUTRAL, False] and "Dernière série" in page.inner_text("#phase")
            skip(20)
            assert look() == [GREEN, False]
            step()
            page.click("#go")
            skip(1)
            assert look() == [NEUTRAL, False] and "Récupération" not in page.inner_text("#chrono")
            skip(20)
            assert look() == [BLUE, False], "The last distance is timed on its own"
            step()
            page.click("#go")
            skip(1)
            assert look()[0] == BLUE
            skip(20)
            assert look() == [GREEN, False]
            step()
            page.click("#go")
            skip(21)
            assert look()[0] == GREEN and "Changement de rôle" in page.inner_text("#phase") and fits()

            # Too short for the early beep: only 3, 2, 1 and the change of phase
            step()
            page.click("#go")
            assert len(beeps(13)) == 4
            # The early beep replaces the signal of the same second: 10, 20, then 3, 2, 1 and the end
            step()
            page.click("#go")
            assert len(beeps(25)) == 2
            step()
            page.click("#go")
            skip(5)
            assert look() == [NEUTRAL, False]
            step()
            page.click("#go")
            assert look() == [NEUTRAL, False] and len(beeps(15)) == 1
            step()
            assert look() == [GREEN, False]

            # Without a timer: large time left above the instructions, and never a beep
            step()
            left = lambda: " ".join(page.inner_text("#duree").split())
            count = page.evaluate("beeps")
            assert left() == "Il reste 15 min" and not page.locator("#chrono").count() and fits()
            assert "Reste" not in page.inner_text("#plage")
            assert page.evaluate("document.getElementById('duree').getBoundingClientRect().bottom <= document.querySelector('.corps ul').getBoundingClientRect().top")
            assert page.evaluate("parseFloat(getComputedStyle(document.querySelector('#duree b')).fontSize)") >= 80
            skip(13 * 60 + 30)
            assert left() == "Il reste 2 min", left()
            skip(60)
            assert re.fullmatch(r"Il reste (29|30|31) s", left()), left()
            assert page.get_attribute("#duree", "data-fin") is None
            skip(40)
            assert re.fullmatch(r"Dépassé de (8|9|10|11) s", left()), left()
            assert page.get_attribute("#duree", "data-fin") == ""
            skip(120)
            assert left() == "Dépassé de 2 min" and fits() and page.evaluate("beeps") == count
            page.evaluate("() => { const d = JSON.parse(localStorage.getItem('bassin-2')); d.lang = 'en'; localStorage.setItem('bassin-2', JSON.stringify(d)) }")
            page.reload()
            assert left() == "Over by 2 min"

            # An unknown value counts as none: the beeps are those of before
            page.evaluate("""() => { const d = JSON.parse(localStorage.getItem('bassin-2')); d.cours = null; d.lang = 'fr'; d.seances[0].bips = 7; localStorage.setItem('bassin-2', JSON.stringify(d)) }""")
            page.reload()
            edit_row(page.locator(".ligne").last)
            assert page.input_value("#bips") == "3"
            launch(page)
            assert "bips" not in db()["cours"]
            page.click("#go")
            assert beeps(26) == []
            assert len(beeps(5)) == 4

            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def cycle_of_session():
    """The cycle on the page of a session and on the sheet, and its privacy when the session is public."""
    url = "http://localhost:8793"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8793", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "alice"], env=env,
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone():
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR").new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                ready(page, url)
                return page
            page = phone()
            page.goto(f"{url}/#code={code}")
            page.fill("#mdp-password", "alice's password")
            page.click("text=Enregistrer")
            signed_in(page, "alice")
            home = lambda: go_home(page)
            steps = "".join(f"\n## Step {i} | 5\nEasy\n! Watcher" for i in range(6))
            for title in ("One", "Two", "Alone"):
                paste(page, f"# {title} | 12:00-13:00, statique{steps}")
                home()
            page.click("text=Nouveau cycle")
            page.fill("#ct", "Six weeks")
            for title in ("One", "Two"):
                page.click("text=Ajouter une séance")
                page.click(f".pile button:has-text('{title}')")
            home()

            # Nothing for a session without a cycle
            row = lambda title: page.locator(".ligne", has_text=title)
            row("Alone").locator("button").first.click()
            assert not page.locator("#cycle").count()
            show_print(page)
            assert not page.locator("#xc").count() and "cycle" not in page.inner_text("#fiche").lower()
            home()
            # The line opens the cycle, from both pages. An empty goal is not shown.
            line = "Cycle « Six weeks », séance 2 sur 2"
            row("Two").locator("button").first.click()
            assert page.inner_text("#cycle") == line
            page.click("#cycle button")
            page.fill("#cb", "Longer sets")
            page.click("[aria-label='Monter Two']")
            home()
            edit_row(row("Two"))
            line = "Cycle « Six weeks », séance 1 sur 2"
            assert page.inner_text("#cycle").split("\n")[0] == line and "Objectif du cycle : Longer sets" in page.inner_text("#cycle")
            page.click("#cycle button")
            assert page.input_value("#ct") == "Six weeks"
            home()

            def shot(name):
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"{name}.png"), full_page=True)
            # Sheet: on both pages of each format, without the goal of the cycle
            row("Two").locator("button").first.click()
            shot("cycle-session")
            show_print(page)
            shot("cycle-sheet")

            def sheet():
                texts = [page.inner_text(f"#fiche .{part}") for part in ("p1", "p2")] + pdf_pages(download(page, "Télécharger en PDF").path())
                with zipfile.ZipFile(download(page, "Télécharger en Word").path()) as file:
                    texts.append(ElementTree.fromstring(file.read("word/header1.xml")).itertext())
                texts[-1] = " ".join(texts[-1])
                assert len(texts) == 5, "The programme and the safety page, one page each"
                assert not any("longer sets" in text.lower() for text in texts)
                return [line.lower() in text.lower() for text in texts]
            assert page.is_checked("#xc") and sheet() == [True] * 5
            page.uncheck("#xc")
            assert sheet() == [False] * 5
            step_back(page)
            show_print(page)
            assert page.is_checked("#xc"), "Checked again each time"
            home()

            # Long name, and a character that the PDF cannot show
            page.locator(".pile > button", has_text="Six weeks").click()
            page.fill("#ct", "🐬" + "W" * 199)
            home()
            row("Two").locator("button").first.click()
            assert page.evaluate("document.documentElement.scrollWidth") <= 384
            show_print(page)
            assert "certains caractères : 🐬." in page.inner_text("[role=status] .alerte")
            page.uncheck("#xc")
            assert not page.locator("[role=status] .alerte").count()
            home()
            page.locator(".pile > button", has_text="WWW").click()
            page.fill("#ct", "Six weeks")
            home()

            # Public session: its owner sees the cycle, a visitor and another account do not
            edit_row(row("Two"))
            page.click("text=Rendre publique")
            page.click("text=Visible par tous, sûr ?")
            assert page.locator("#cycle").count()
            sent(page)
            visitor, other = phone(), phone()
            other.click("text=Créer un compte")
            other.fill("#nom", "bob")
            other.fill("#mdp-password", "bob's password")
            other.fill("#mdp-encore", "bob's password")
            other.click("button[type=submit]")
            signed_in(other, "bob")
            ready(other, url, ("/api/public", "/api/templates"))
            for reader in (visitor, other):
                hidden = lambda: not reader.locator("#cycle, #xc").count() and "six weeks" not in reader.inner_text("body").lower()
                open_public(reader)
                reader.locator(".ligne", has_text="Two").locator("button").first.click()
                for button in (PRINT, "text=‹ Retour", "text=Lancer cette séance", PRINT):
                    assert hidden()
                    reader.click(button)
                assert reader.locator("#fiche").count() and hidden()
                for path in ("/api/public", "/api"):
                    answer = reader.evaluate("path => fetch(path).then(r => r.text())", path)
                    assert "Six weeks" not in answer and "Longer sets" not in answer, path
                assert "Two" in reader.evaluate("fetch('/api/public').then(r => r.text())")
            # Nor in the copy made by this account
            ready(other, url, ("/api/public", "/api/templates"))
            open_public(other)
            other.locator(".ligne", has_text="Two").locator("text=Dupliquer").click()
            assert other.input_value("#ti") == "Two (copie)" and hidden()

            # English, without a network
            page.context.set_offline(True)
            home()
            choose(page, "#langue", "en")
            row("Two").locator("button").first.click()
            assert page.inner_text("#cycle").split() == "Cycle “Six weeks”, session 1 of 2 Goal of the cycle: Longer sets".split(), page.inner_text("#cycle")
            show_print(page)
            assert "Show the cycle" in page.inner_text("label.coche") and "cycle “six weeks”, session 1 of 2" in page.inner_text("#fiche").lower()
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def exam_tests():
    """Exam tests among the provided exercises, grouped by federation, in both languages, on a phone that already has data."""
    expected = [
        ("AEL", "statique 1:30", "static 1:30", "1 x 1:30 signal 0:15"), ("AEL", "25 m", "25 m", "1 x 25 m"),
        ("AP", "statique 2:00", "static 2:00", "1 x 2:00 signal 0:15"), ("AP", "50 m", "50 m", "1 x 50 m"),
        ("AP", "4 x 25 m, départ 1:15", "4 x 25 m, start every 1:15", "4 x 25 m départ 1:15"),
        ("ACEL", "statique 2:30", "static 2:30", "1 x 2:30 signal 0:15"), ("ACEL", "50 m", "50 m", "1 x 50 m"),
        ("ACEL", "4 x 25 m, départ 1:15", "4 x 25 m, start every 1:15", "4 x 25 m départ 1:15"),
        ("AC", "statique 3:00", "static 3:00", "1 x 3:00 signal 0:15"), ("AC", "75 m", "75 m", "1 x 75 m"),
        ("AC", "4 x 50 m, départ 2:00", "4 x 50 m, start every 2:00", "4 x 50 m départ 2:00"),
        ("IE", "statique 1:00 puis 25 m en 30 s", "static 1:00 then 25 m in 30 s", "1 x 1:30 signal 0:15"),
        ("IE", "3 x 50 m, départ 1:45", "3 x 50 m, start every 1:45", "3 x 50 m départ 1:45"),
        ("IE", "400 m palmes", "400 m with fins", "libre"), ("IE", "mannequin", "mannequin", "libre"), ("IE", "sauvetage", "rescue", None)]
    # Federation, level in French and English, static, then distances with and without fins. Values of issue 65
    others = [
        ("AIDA", "2", "2", "2:00", 40, 0), ("AIDA", "3", "3", "2:45", 55, 0), ("AIDA", "4", "4", "3:30", 70, 0),
        ("PADI", "Freediver", "Freediver", "1:30", 25, 0), ("PADI", "Advanced", "Advanced", "2:30", 50, 0), ("PADI", "Master", "Master", "3:30", 70, 0),
        ("CMAS", "Découverte", "Discovery", "1:00", 15, 0), ("CMAS", "1 étoile", "1 star", "1:30", 25, 0),
        ("CMAS", "2 étoiles", "2 star", "2:30", 50, 0), ("CMAS", "3 étoiles", "3 star", "3:30", 75, 0),
        ("Molchanovs", "1", "1", "1:30", 30, 0), ("Molchanovs", "2", "2", "2:30", 50, 35),
        ("Molchanovs", "3", "3", "3:30", 75, 50), ("Molchanovs", "4", "4", "5:00", 100, 75)]
    ffessm = len(expected)
    for fed, fr, en, static, fins, none in others:
        code = (f"{fed} {fr}", f"{fed} {en}")
        expected += [(code, f"statique {static}", f"static {static}", f"1 x {static} signal 0:15"), (code, f"{fins} m", f"{fins} m", f"1 x {fins} m")]
        expected += [(code, f"{none} m sans palmes", f"{none} m no fins", f"1 x {none} m")] if none else []
    assert len(expected) - ffessm == 31
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-proxy-server"])
        errors = []
        url = (SERVER.parent / "static" / "index.html").as_uri()
        mine = {"id": "mine", "nom": "My exercise", "cat": "Autre", "min": 5, "lignes": ["Easy"], "ch": None, "pour": "deux", "net": 1}
        # type-7, hidden before the update, is still “Canards”
        seed = {"seances": [], "biblio": [mine], "bilans": [], "modeles": [], "cours": None, "moi": "", "sync": {}}
        for lang in ("fr", "en"):
            page = local_page(browser, errors, clock=True)
            page.goto(url)
            page.evaluate("([d, l]) => { localStorage.setItem('bassin-2', JSON.stringify({ ...d, lang: l })); localStorage.setItem('bassin-communs', JSON.stringify({ hidden: ['type-7'] })) }", [seed, lang])
            page.reload()
            title = lambda code, fr, en: f"Examen {code if isinstance(code, str) else code[0]} : {fr}" if lang == "fr" else f"{code if isinstance(code, str) else code[1]} exam: {en}"
            folded = lambda: page.locator("details.fed > summary").all_inner_texts()
            lines = lambda *counts: [(f"Épreuves {f} ({n})" if lang == "fr" else f"{f} tests ({n})") for f, n in zip(("FFESSM", "AIDA", "PADI", "CMAS", "Molchanovs"), counts)]
            paste_button, add, library = (("Coller un texte", "Ajouter", "+ Exercice type") if lang == "fr" else ("Paste a text", "Add", "+ Saved exercise"))
            paste_page(page)
            page.fill("#imp", "# Exam | 12:00-15:00, " + ("dynamique" if lang == "fr" else "dynamic") + "\n## First | 5")
            page.click(f"button:text-is('{add}')")
            # Those just chosen also come first, under “Recent”
            listed = "[data-zone]:not([data-zone=Récents], [data-zone=Recent]) .exrang > button:first-child"
            for code, fr, en, _ in expected:
                page.click(f"text={library}")
                assert folded() == lines(16, 6, 6, 8, 11) and page.locator("details.fed[open]").count() == 0, folded()
                names = page.locator(listed).evaluate_all("l => l.map(x => x.firstChild.textContent)")
                assert "My exercise" in names and ("Canards" if lang == "fr" else "Duck dives") not in names and len(names) == 63, names
                button = page.locator(listed).nth(names.index(title(code, fr, en)))
                assert not button.is_visible()
                button.locator("xpath=ancestor::details/summary").click()
                button.click()
            data = page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            assert data["biblio"] == [mine], "Personal exercises do not change"
            steps = data["seances"][-1]["ex"][1:]
            year = {"fr": ("juillet", "février"), "en": ("July", "February")}[lang]
            for step, (code, fr, en, timer) in zip(steps, expected, strict=True):
                assert step["nom"] == title(code, fr, en)
                ours = isinstance(code, str)
                if ours:
                    assert year[code == "IE"] + " 2026" in step["lignes"][-1], step
                else:
                    fed = code[0].split()[0]
                    assert step["lignes"][-1] == (f"Valeur publiée par {'la CMAS' if fed == 'CMAS' else fed}, lue en janvier 2027. Le document officiel en vigueur fait foi." if lang == "fr" else f"Value published by {fed}, read in January 2027. The official document in force prevails."), step
                    extra = {"PADI Freediver": ("Même valeur pour Basic Freediver", "Same value for Basic Freediver"),
                             "PADI Advanced": ("Moins de 18 ans : " + ("2:00" if "stat" in fr else "40 m"), "Under 18: " + ("2:00" if "stat" in fr else "40 m"))}.get(code[0])
                    if fed == "Molchanovs" and "stat" not in fr and "sans" not in fr:
                        extra = ("Avec deux palmes", "With bifins")
                    assert step["lignes"][:-1] == ([extra[lang == "en"]] if extra else []), step
                assert (step["lignes"][0] in ("! Pas de lestage", "! No weights")) == (ours and code != "IE" and step["cat"] == "Statique"), step
                assert step["cat"] == ("Statique" if "stat" in fr else "Autre" if fr in ("mannequin", "sauvetage") else "Dynamique"), step
            action(page, "Copier le texte" if lang == "fr" else "Copy the text")
            text = page.input_value("#tx").replace("start every", "start").split("\n## ")[2:]
            timers = [next((l[2:] for l in block.split("\n") if l.startswith("> ")), None) for block in text]
            words = lambda t: t if lang == "fr" or t is None else t.replace("libre", "free").replace("départ", "starts")
            assert timers == [words(e[3]) for e in expected], timers
            # Library: numbers follow the filters, and a line stays open after looking at an exercise
            page.goto(url)
            open_library(page)
            page.click("button:text-is('" + ("Statique" if lang == "fr" else "Static") + "')")
            assert folded() == lines(7, 3, 3, 4, 4), folded()
            page.click("button:text-is('" + ("Dynamique" if lang == "fr" else "Dynamic") + "')")
            assert folded() == lines(12, 3, 3, 4, 7), folded()
            page.locator("details.fed > summary", has_text="AIDA").click()
            if os.environ.get("SHOTS"):
                page.screenshot(path=os.environ["SHOTS"] + f"/federations-{lang}.png", full_page=True)
            page.click("text=Examen AIDA 3 : 55 m" if lang == "fr" else "text=AIDA 3 exam: 55 m")
            page.click("text=‹ Retour" if lang == "fr" else "text=‹ Back")
            assert page.locator("details.fed[open] > summary").all_inner_texts() == lines(0, 3)[1:]

        # The timer of the 400 m counts up, and its time stays on screen once stopped
        page = local_page(browser, errors, clock=True)
        page.goto(url)
        paste(page, "# Swim | 12:00-13:00, dynamique\n## First | 5")
        page.click("text=+ Exercice type")
        page.click("text=Épreuves FFESSM (16)")
        page.click("text=Examen IE : 400 m palmes")
        launch(page)
        page.click("text=Étape suivante")
        if os.environ.get("SHOTS"):
            page.screenshot(path=os.environ["SHOTS"] + "/exam.png")
        page.click("#go")
        page.clock.run_for(65_000)
        page.click("#go")
        shown = page.inner_text("#temps")
        page.clock.run_for(10_000)
        assert shown == page.inner_text("#temps") and shown in ("1:05", "1:06"), shown
        assert not errors, errors
        browser.close()


def provided_exercises():
    """The administrator changes, deletes and restores the provided exercises, and exercises are copied from sessions."""
    url = "http://localhost:8789"
    shots = os.environ.get("SHOTS")
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8789", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env, capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone():
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR", service_workers="block").new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            def library(page):
                ready(page, url, ("/api/templates",))
                open_library(page)

            def button(page, name):
                return page.locator(f"button:text-is('{name}')")

            def shot(page, name):
                assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
                if shots:
                    page.screenshot(path=f"{shots}/{name}.png", full_page=True)

            db = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            order = lambda page, body: page.evaluate("""async b => (await fetch("/api/account/exercise", {method: "POST", body: JSON.stringify(b),
                headers: {"X-Apnea-Deck": "1", "Content-Type": "application/json"}})).status""", body)
            offered = lambda page, item: page.evaluate("async i => (await (await fetch('/api/templates')).json()).exercises.find(e => e.id === i)", item)

            david, bob, visitor = phone(), phone(), phone()
            david.goto(f"{url}/#code={code}")
            david.fill("#mdp-password", "david's password")
            david.click("text=Enregistrer")
            signed_in(david, "david")
            ready(bob, url)
            bob.evaluate("""() => fetch("/api/account/register", {method: "POST", body: JSON.stringify({name: "bob", password: "bob's password", lang: "fr"}),
                headers: {"X-Apnea-Deck": "1", "Content-Type": "application/json"}})""")

            # Change one: both languages, and the safety lines are compared first
            library(david)
            david.click("text=Position avec planche")
            david.click("text=Modifier pour tous")
            assert david.input_value("#nm-en") == "Body position with a kickboard" and david.input_value("#ls-en") == "Safety by the previous diver"
            assert david.is_visible("#nm-fr") and not david.is_visible("#nm-en"), "The language of the app first"
            shot(david, "one-language")
            david.select_option("#autre-langue", "en")
            david.fill("#nm-fr", "")
            david.fill("#nm-en", "")
            button(david, "Enregistrer").click()
            david.wait_for_selector("text=Donnez un nom à l'exercice.")
            # No language is required: an emptied safety instruction is shown as written in the other one
            david.fill("#nm-fr", "Planche")
            david.fill("#ls-en", "")
            button(david, "Enregistrer").click()
            assert "Sécurité par le précédent" in david.inner_text("#verif") and "Aucune" not in david.inner_text("#verif")
            david.fill("#nm-en", "Kickboard")
            david.fill("#mi", "12")
            david.fill("#ls-en", "Watch")
            button(david, "Enregistrer").click()
            check = david.locator("#verif")
            assert check.locator("h3").all_inner_texts() == ["En anglais"] and "Safety by the previous diver" in check.inner_text() and "Watch" in check.inner_text()
            assert "L'autre garde l'ancien" in check.inner_text(), "Changed in one language only"
            shot(david, "safety")
            # Changed again after the comparison: it is shown again, and nothing has been sent
            david.fill("#ls-en", "Another one")
            david.click("text=Confirmer ces consignes de sécurité")
            david.wait_for_selector("#verif >> text=Another one")
            assert offered(david, "type-6") is None
            david.click("text=Confirmer ces consignes de sécurité")
            david.wait_for_selector("h1:text-is('Bibliothèque')")
            assert "modifié" in david.locator("button", has_text="Planche").first.inner_text()
            # Without the network, nothing is lost
            david.click("text=Planche")
            david.click("text=Modifier pour tous")
            david.fill("#nm-fr", "Hors réseau")
            david.context.set_offline(True)
            button(david, "Enregistrer").click()
            david.wait_for_selector("text=Impossible pour le moment")
            assert david.input_value("#nm-fr") == "Hors réseau"
            david.context.set_offline(False)

            # Everyone gets it at the same place, without the mark or the buttons, offline too
            library(visitor)
            visitor.context.set_offline(True)
            names = visitor.locator(".exrang > button:first-child").evaluate_all("l => l.map(x => x.firstChild.textContent)")
            assert names.index("Planche") == names.index("Demi-tours") + 1 and "Position avec planche" not in names
            visitor.click("text=Planche")
            assert "exercice 12" in visitor.inner_text("#app") and "modifié" not in visitor.inner_text("#app")
            assert visitor.locator("text=pour tous").count() == 0
            visitor.context.set_offline(False)
            visitor.evaluate("() => { const d = JSON.parse(localStorage.getItem('bassin-2')); d.lang = 'en'; localStorage.setItem('bassin-2', JSON.stringify(d)) }")
            ready(visitor, url, ("/api/templates",))
            open_library(visitor)
            visitor.click("text=Kickboard")
            assert "Another one" in visitor.inner_text("#app")

            # An exam test: the source has to be checked, and it stays under its federation
            library(david)
            david.click("text=Épreuves AIDA (6)")
            david.click("text=Examen AIDA 2 : 40 m")
            david.click("text=Modifier pour tous")
            david.fill("#nm-fr", "Examen AIDA 2 : 45 m")
            button(david, "Enregistrer").first.click()
            david.wait_for_selector("text=Vérifiez que le document et la date cités")
            david.locator("#verif button").click()
            david.wait_for_selector("text=Épreuves AIDA (6)")
            assert david.locator("details.fed[open] >> text=Examen AIDA 2 : 45 m").count() == 1

            # A new version provides something else: only the administrator is told, and chooses
            def updated():
                change = offered(david, "type-6")
                base = {**change.pop("base"), "min": 99}
                assert order(david, {"id": "type-6", "exercise": {k: v for k, v in change.items() if k != "id"}, "base": base}) == 200
                library(david)
                david.locator("#changes button").click()
                assert david.locator("#compare h3", has_text="Votre version").count() == david.locator("#compare h3", has_text="Texte fourni").count() == 1

            updated()
            shot(david, "compare")
            ready(visitor, url, ("/api/templates",))
            open_library(visitor)
            assert visitor.locator("#changes").count() == 0
            david.click("text=Garder ma version")
            david.wait_for_selector("h1:text-is('Bibliothèque')")
            assert david.locator("#changes").count() == 0 and offered(david, "type-6")["fr"]["nom"] == "Planche"
            updated()
            david.click("text=Reprendre le texte fourni")
            button(david, "Sûr ?").click()
            david.wait_for_selector("button:has-text('Position avec planche')")
            assert offered(david, "type-6") is None
            david.click("text=Épreuves AIDA (6)")
            david.click("text=Examen AIDA 2 : 45 m")
            david.click("text=Revenir au texte fourni")
            button(david, "Sûr ?").click()
            david.wait_for_selector("h1:text-is('Bibliothèque')")
            assert offered(david, "type-33") is offered(david, "type-34") is None

            # Delete and restore. The introduction stays, and its changed version starts the empty sessions
            david.click("text=Canards")
            shot(david, "actions")
            david.click("text=Supprimer pour tous")
            david.click("text=Disparaît pour tous, sûr ?")
            david.click("text=Exercices supprimés (1)")
            assert david.locator(".exrang > button:first-child", has_text="Canards").count() == 0
            shot(david, "deleted")
            ready(visitor, url, ("/api/templates",))
            open_library(visitor)
            assert visitor.locator("text=Duck dives").count() == 0 and visitor.locator("text=Deleted").count() == 0
            david.click("text=Rétablir pour tous")
            david.wait_for_selector(".exrang > button:first-child:has-text('Canards')")
            david.click("text=Introduction")
            assert david.locator("text=Masquer pour tous").count() == 1 and david.locator("text=Supprimer pour tous").count() == 0
            david.click("text=Modifier pour tous")
            david.fill("#li-fr", "Bienvenue")
            button(david, "Enregistrer").click()
            david.wait_for_selector("h1:text-is('Bibliothèque')")
            # An old phone may still have its own copy, never changed: it does not take the place of the new one
            bob.goto("about:blank")
            bob.goto(url)
            bob.evaluate("""() => { const d = JSON.parse(localStorage.getItem('bassin-2')); d.biblio.push({id: "type-1", nom: "Introduction", cat: "Autre", min: 5,
                lignes: ["Objectif de la séance", "! Aucune hyperventilation", "! Sortir avant est toujours permis"], ch: null}); localStorage.setItem('bassin-2', JSON.stringify(d)) }""")
            ready(bob, url, ("/api/templates",))
            new_session(bob)
            bob.click("text=Apnée statique")
            bob.click("text=Séance vide")
            assert db(bob)["seances"][-1]["ex"][0]["lignes"] == ["Bienvenue", "! Aucune hyperventilation", "! Sortir avant est toujours permis"]

            # Copy from one's own session: only the exercise, and the session does not change
            bob.evaluate("""() => { const d = JSON.parse(localStorage.getItem('bassin-2')); const step = (nom, o) => ({id: nom.toLowerCase(), nom, cat: "Statique", min: 10, lignes: ["Calme", "! Regarder"], ch: {t: "series", n: 2, durs: [60], repos: [90], bin: false, sig: 15, avant: 30}, ...o});
                d.seances = [{id: "pub", titre: "Publique", enc: "Someone", note: "", debut: "20:00", fin: "21:00", net: 1, disc: "statique", public: true, ex: [step("Nouveau", {mep: 3})]},
                    {id: "old", titre: "Ancienne", enc: "Someone", note: "", debut: "20:00", fin: "21:00", disc: "statique", faite: "2026-12-01", date: "2026-12-01", ex: [step("Vieux")]}];
                localStorage.setItem('bassin-2', JSON.stringify(d)) }""")
            ready(bob, url)
            before = db(bob)["seances"]
            edit_row(bob.locator(".ligne", has_text="Publique"))
            bob.click(".ouvre")
            assert bob.locator("text=Copier dans les communs").count() == 0
            bob.click("text=Copier dans mes exercices types")
            bob.wait_for_selector("text=Copié dans vos exercices types.")
            copied = db(bob)["biblio"][-1]
            assert copied.pop("id") != "nouveau"
            timer = {"t": "series", "n": 2, "durs": [60], "repos": [90], "bin": False, "sig": 15, "avant": 30}
            assert copied == {"nom": "Nouveau", "cat": "Statique", "min": 10, "mep": 3, "lignes": ["Calme", "! Regarder"], "ch": timer, "net": 1, "pour": "statique"}, copied
            sent(bob)
            ready(bob, url)
            bob.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
            edit_row(bob.locator(".ligne", has_text="Ancienne"))
            bob.click(".ouvre")
            bob.click("text=Copier dans mes exercices types")
            copied = db(bob)["biblio"][-1]
            assert copied["nom"] == "Vieux" and copied["net"] == 1 and copied["min"] < 10, "The setup is no longer in the duration"
            assert db(bob)["seances"] == before

            # From someone else's public session: nothing without an account, and the administrator can offer it to everyone
            ready(visitor, url, ("/api/public",))
            open_public(visitor)
            visitor.click(".ligne >> text=Publique")
            assert visitor.locator("text=Copy to").count() == 0
            ready(david, url, ("/api/public",))
            open_public(david)
            david.click(".ligne >> text=Publique")
            shot(david, "session")
            david.click("text=Copier dans mes exercices types")
            david.wait_for_selector("text=Copié dans vos exercices types.")
            david.click("text=Copier dans les communs")
            david.wait_for_selector("text=Toute personne qui a l'adresse pourra voir cet exercice.")
            david.fill("#nm", "Partagé")
            button(david, "Enregistrer").click()
            david.click("text=Visible par tous, sûr ?")
            david.wait_for_selector("text=Copié dans les communs.")
            assert [e["nom"] for e in db(david)["biblio"]] == ["Nouveau"], "What is shared belongs to no account"
            ready(visitor, url, ("/api/templates",))
            open_library(visitor)
            assert visitor.locator("text=Partagé").count() == 1
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def provided_sessions():
    """The administrator changes, deletes and restores the provided session templates, without having to write in both languages."""
    url = "http://localhost:8795"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8795", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env, capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone(language="fr-FR"):
                page = browser.new_context(viewport={"width": 384, "height": 800}, locale=language, service_workers="block").new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            def templates(page):
                ready(page, url, ("/api/templates",))
                open_templates(page)

            def shot(page, name):
                assert page.evaluate("document.documentElement.scrollWidth") <= 384, "No sideways scrolling"
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"{name}.png"), full_page=True)

            button = lambda page, name: page.locator(f"button:text-is(\"{name}\")")
            offered = lambda page: page.evaluate("async () => (await (await fetch('/api/templates')).json()).sessions")
            order = lambda page, body: page.evaluate("""async b => (await fetch("/api/account/sessiontemplate", {method: "POST", body: JSON.stringify(b),
                headers: {"X-Apnea-Deck": "1", "Content-Type": "application/json"}})).status""", body)
            names = lambda page: page.locator(".exo h3").all_inner_texts()

            david, visitor, english = phone(), phone(), phone("en-GB")
            david.goto(f"{url}/#code={code}")
            david.fill("#mdp-password", "david's password")
            david.click("text=Enregistrer")
            signed_in(david, "david")
            templates(visitor)
            visitor.click("text=Relaxation et statique")
            assert visitor.locator("text=pour tous").count() == 0

            # Nothing changed: leaving asks nothing. Something changed: it does, and the draft is still there
            templates(david)
            david.click("text=Relaxation et statique")
            shot(david, "provided-session")
            david.click("text=Modifier pour tous")
            assert david.input_value("#ti-fr") == "Relaxation et statique" and david.input_value("#ti-en") and not david.is_visible("#ti-en")
            step_back(david)
            david.click("text=Modifier pour tous")
            david.fill("#ti-fr", "Détente")
            step_back(david)
            david.wait_for_selector("text=Changements non enregistrés. Quitter ?")
            shot(david, "leave")
            david.click("text=Revenir au modèle")
            assert david.input_value("#ti-fr") == "Détente" and offered(david) == []

            # The French title only, an exercise in French only, a provided one, and one removed with its safety instruction
            david.select_option("#autre-langue", "en")
            david.fill("#ti-en", "")
            button(david, "+ Exercice libre").click()
            button(david, "Enregistrer").click()
            david.wait_for_selector("text=Donnez un nom à l'exercice.")
            david.fill("#nm-fr", "Bulles")
            david.fill("#ls-fr", "Toujours à deux")
            shot(david, "draft-exercise")
            button(david, "Enregistrer").click()
            button(david, "+ Exercice type").click()
            david.click("text=Canards")
            assert names(david)[-2:] == ["Bulles", "Canards"]
            button(david, "Canards").click()
            assert david.input_value("#nm-en") == "Duck dives", "A provided exercise brings both languages"
            step_back(david)
            button(david, "Statique hypercapnie").click()
            david.click("text=Retirer")
            button(david, "Sûr ?").click()
            button(david, "Enregistrer").click()
            check = david.locator("#verif")
            check.wait_for()
            assert check.locator("h3").all_inner_texts() == ["En français", "En anglais"]
            assert check.locator("text=Maintien de la ronde").count() == 1 and check.locator("text=Bulles : Toujours à deux").count() == 1
            shot(david, "draft")
            assert offered(david) == []
            david.context.set_offline(True)
            david.click("text=Confirmer ces consignes de sécurité")
            david.wait_for_selector("text=Impossible pour le moment")
            david.context.set_offline(False)
            button(david, "Enregistrer").click()
            david.click("text=Confirmer ces consignes de sécurité")
            david.wait_for_selector("button:has-text('Détente')")
            assert "modifié" in david.locator("button", has_text="Détente").inner_text()
            assert offered(david)[0]["en"]["titre"] == ""

            # Everyone gets it, offline too, and in English what is only in French is shown as it is
            templates(visitor)
            visitor.context.set_offline(True)
            visitor.click("text=Détente")
            assert "Bulles" in visitor.inner_text("#app") and "modifié" not in visitor.inner_text("#app")
            visitor.context.set_offline(False)
            templates(english)
            english.click("text=Détente")
            text = english.inner_text("#app")
            assert "Bulles" in text and "Toujours à deux" in text and "Duck dives" in text and "Warm-up" in text
            english.click("text=Create a session")
            assert english.input_value("#ti") == "Détente"
            made = english.evaluate("JSON.parse(localStorage.getItem('bassin-2')).seances.at(-1)")
            assert "fr" not in made and not any("fr" in e or "pour" in e for e in made["ex"]), "An ordinary session"

            # At least one exercise
            templates(david)
            david.click("text=Demi-tours et hypercapnie")
            david.click("text=Modifier pour tous")
            while names(david):
                david.locator(".exo h3 button").first.click()
                david.click("text=Retirer")
                button(david, "Sûr ?").click()
            button(david, "Enregistrer").click()
            david.wait_for_selector("text=Gardez au moins un exercice.")
            step_back(david)
            david.click("text=Quitter sans enregistrer")
            assert david.locator("h3", has_text="Séries").count(), "The draft is gone"

            # A new version provides something else: only the administrator is told
            change = offered(david)[0]
            base = {**change.pop("base"), "fin": "23:00"}
            assert order(david, {"id": change.pop("id"), "session": change, "base": base}) == 200
            templates(david)
            david.click("#changes button")
            assert david.locator("#compare h3", has_text="Texte fourni").count() == 1
            shot(david, "compare-session")
            templates(visitor)
            assert visitor.locator("#changes").count() == 0
            david.click("text=Garder ma version")
            david.wait_for_selector("button:has-text('Détente')")
            assert david.locator("#changes").count() == 0

            # Delete, restore, and return to the provided text
            david.click("text=Détente")
            david.click("text=Supprimer pour tous")
            david.click("text=Disparaît pour tous, sûr ?")
            david.click("text=Modèles supprimés (1)")
            shot(david, "deleted-session")
            templates(visitor)
            assert visitor.locator("text=Détente").count() == 0 and visitor.locator("text=supprimés").count() == 0
            new_session(visitor)
            david.click("text=Rétablir pour tous")
            david.click("button:has-text('Détente')")
            david.click("text=Revenir au texte fourni")
            button(david, "Sûr ?").click()
            david.wait_for_selector("button:has-text('Relaxation et statique')")
            assert offered(david) == []
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def content_manager():
    """A content manager changes what is shared with everyone, and sees nothing of the accounts."""
    url = "http://localhost:8801"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8801", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env, capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone(language="fr-FR", **options):
                page = browser.new_context(**{"viewport": {"width": 320, "height": 700}, "locale": language, "service_workers": "block", **options}).new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            def shot(page, name):
                assert page.evaluate("document.documentElement.scrollWidth") <= 320, f"No sideways scrolling: {name}"
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"manager-{name}.png"), full_page=True)

            post = lambda page, action, body: page.evaluate("""async ([a, b]) => { const r = await fetch("/api/account/" + a, {method: "POST", body: JSON.stringify(b),
                headers: {"X-Apnea-Deck": "1", "Content-Type": "application/json"}}); return [r.status, await r.json()] }""", [action, body])
            offered = lambda page: page.evaluate("async () => (await (await fetch('/api/templates')).json()).items")
            button = lambda page, name: page.locator(f"button:text-is(\"{name}\")")

            def library(page, templates=False):
                ready(page, url, ("/api/templates",))
                (open_templates if templates else open_library)(page)

            def confirm(page, name, text="Sûr ?"):
                button(page, name).click()
                button(page, text).click()

            david, bob = phone(), phone()
            david.goto(f"{url}/#code={code}")
            david.fill("#mdp-password", "david's password")
            david.click("text=Enregistrer")
            signed_in(david, "david")
            bob.goto(url)
            post(bob, "register", {"name": "bob", "password": "bob's password"})
            step = {"id": "e1", "nom": "Ensemble", "cat": "Statique", "min": 10, "lignes": ["Calme", "! Un encadrant par binôme"], "ch": None, "net": 1, "pour": "statique"}
            template = {"id": "m1", "titre": "Soirée", "note": "", "debut": "20:00", "fin": "21:00", "net": 1, "disc": "statique", "ex": [step]}
            for kind, item in (("biblio", step), ("modeles", template)):
                assert post(david, "shared", {"action": "add", "kind": kind, "id": item["id"], "item": item})[0] == 200

            # An ordinary account changes nothing. Named by the administrator, after a warning, without a password
            library(bob)
            bob.click("text=Ensemble")
            assert button(bob, "Copier dans les miens").count() == 1 and button(bob, "Modifier pour tous").count() == 0
            ready(david, url)
            open_admin(david, "Gérer les comptes")
            david.locator("button:text-is('Nommer gestionnaire')").click()
            david.wait_for_selector("text=Il pourra changer les contenus communs et les consignes de sécurité, sûr ?")
            shot(david, "name")
            button(david, "Sûr ?").click()
            david.wait_for_selector("button:text-is('Retirer le rôle de gestionnaire')")
            david.select_option("#etat-compte", "gere")
            assert david.locator("h3", has_text="bob").count() == 1 and david.locator("h3", has_text="david").count() == 0
            shot(david, "accounts")

            # Their settings: the content, not the accounts
            ready(bob, url)
            open_settings(bob)
            shot(bob, "settings")
            assert bob.locator("text=Administration").count() == 1 and bob.locator("text=Gérer les comptes").count() == 0
            assert bob.locator("button:has-text('Objectifs par niveau')").count() == 1 and bob.locator("button:has-text('Page sécurité')").count() == 1

            # A shared exercise added by someone else: the safety instructions are compared
            library(bob)
            bob.click("text=Ensemble")
            shot(bob, "exercise")
            button(bob, "Modifier pour tous").click()
            bob.locator("textarea").last.fill("Deux encadrants par binôme")
            button(bob, "Enregistrer").click()
            bob.wait_for_selector("text=Vous changez des consignes de sécurité. Comparez avant d'enregistrer.")
            shot(bob, "compare")
            assert "Un encadrant" in json.dumps(offered(bob))
            button(bob, "Confirmer ces consignes de sécurité").click()
            bob.wait_for_selector("button:has-text('Ensemble') >> text=ajouté aux communs")
            assert next(i for i in offered(david) if i["kind"] == "biblio")["item"] == {**step, "lignes": ["Calme", "! Deux encadrants par binôme"]}

            # Two people at once: the second one is told, and nothing is overwritten
            library(david)
            david.click("text=Ensemble")
            button(david, "Modifier pour tous").click()
            david.fill("#nm", "Version de David")
            library(bob)
            bob.click("text=Ensemble")
            button(bob, "Modifier pour tous").click()
            bob.fill("#nm", "Version de Bob")
            button(bob, "Enregistrer").click()
            bob.wait_for_selector("button:has-text('Version de Bob')")
            button(david, "Enregistrer").click()
            david.wait_for_selector("text=Quelqu'un d'autre vient de modifier ce contenu. Rouvrez-le avant de le changer.")
            assert david.input_value("#nm") == "Version de David", "What was typed is still there"
            shot(david, "conflict")
            assert "Version de David" not in json.dumps(offered(david))

            # Back to an earlier version, through the form
            bob.click("text=Version de Bob")
            button(bob, "Versions précédentes").click()
            bob.locator("button:has-text('Ensemble')").last.click()
            button(bob, "Reprendre cette version").click()
            button(bob, "Enregistrer").click()
            button(bob, "Confirmer ces consignes de sécurité").click()
            bob.wait_for_selector("button:has-text('Ensemble') >> text=ajouté aux communs")
            assert next(i for i in offered(david) if i["kind"] == "biblio")["item"] == step

            # Hidden, shown, deleted and restored
            bob.click("text=Ensemble")
            confirm(bob, "Masquer pour tous")
            bob.wait_for_selector("button:has-text('Ensemble') >> text=masqué")
            visitor = phone("en-GB", color_scheme="dark")
            library(visitor)
            assert visitor.locator("text=Ensemble").count() == 0
            bob.click("text=Ensemble")
            button(bob, "Afficher de nouveau").click()
            bob.click("button:has-text('Ensemble')")
            confirm(bob, "Supprimer pour tous", "Disparaît pour tous, sûr ?")
            bob.wait_for_selector("text=Exercices supprimés (1)")
            library(david)
            david.click("text=Exercices supprimés (1)")
            button(david, "Rétablir pour tous").click()
            david.wait_for_selector("button:has-text('Ensemble') >> text=ajouté aux communs")

            # A template: what is typed is not sent before saving, and its safety instructions are compared
            library(bob, True)
            bob.click("text=Soirée")
            shot(bob, "template")
            button(bob, "Modifier pour tous").click()
            bob.fill("#ti", "Soirée calme")
            shot(bob, "template-form")
            assert "Soirée calme" not in json.dumps(offered(bob))
            bob.click(".ouvre")
            bob.locator("textarea").last.fill("")
            button(bob, "Enregistrer").click()
            bob.wait_for_selector("#ti")
            button(bob, "Enregistrer").click()
            bob.wait_for_selector("text=Vous changez des consignes de sécurité. Comparez avant d'enregistrer.")
            assert "Un encadrant par binôme" in bob.inner_text("#verif")
            button(bob, "Confirmer ces consignes de sécurité").click()
            bob.wait_for_selector("button:has-text('Soirée calme') >> text=ajouté aux communs")
            assert not any("brouillon" in json.dumps(s) for s in json.loads(bob.evaluate("localStorage.getItem('bassin-2')"))["seances"])

            # Without a network, nothing changes and the person is told
            bob.click("text=Soirée calme")
            bob.context.set_offline(True)
            confirm(bob, "Supprimer pour tous", "Disparaît pour tous, sûr ?")
            bob.wait_for_selector("text=Impossible pour le moment.")
            bob.context.set_offline(False)
            assert len(offered(david)) == 2

            # A phone that kept an exercise shared by an earlier version, moved on the server since: once only, without it in "Mine"
            old = {**step, "id": "old", "nom": "Ancien partage", "commun": True}
            account = bob.evaluate("JSON.parse(localStorage.getItem('bassin-2')).compte.id")
            put = lambda page, item: page.evaluate("""async ([i, a]) => (await fetch("/api/biblio/" + i.id, {method: "PUT", body: JSON.stringify(i),
                headers: {"X-Apnea-Deck": "1", "X-Apnea-Deck-Account": String(a), "Content-Type": "application/json"}})).status""", [item, account])
            assert put(bob, old) == 200
            library(bob)
            bob.wait_for_selector("text=Ancien partage")
            assert post(bob, "shared", {"action": "add", "kind": "biblio", "id": "old", "item": old, "move": True})[0] == 200
            library(bob)
            bob.wait_for_selector("button:has-text('Ancien partage') >> text=ajouté aux communs")
            bob.wait_for_function("!JSON.parse(localStorage.getItem('bassin-2')).biblio.some(e => e.id === 'old')")
            library(bob)
            assert bob.locator("button:has-text('Ancien partage')").count() == 1
            shot(bob, "library")

            # English and dark
            post(visitor, "login", {"name": "bob", "password": "bob's password"})
            library(visitor)
            visitor.wait_for_selector("button:has-text('Ensemble') >> text=added to the shared ones")
            visitor.click("text=Ensemble")
            button(visitor, "Change for everyone").click()
            shot(visitor, "english")

            # The role is removed: what was added stays, and the phone no longer offers any change
            ready(david, url)
            open_admin(david, "Gérer les comptes")
            confirm(david, "Retirer le rôle de gestionnaire", "Rôle retiré, sûr ?")
            david.wait_for_selector("button:text-is('Nommer gestionnaire')")
            library(bob)
            bob.click("text=Ancien partage")
            assert button(bob, "Modifier pour tous").count() == 0 and button(bob, "Copier dans les miens").count() == 1
            assert post(bob, "sheet", {"fr": {}, "en": {}})[0] == 403
            open_settings(bob) if bob.locator("#onglets").is_visible() else ready(bob, url)
            assert bob.locator("text=Administration").count() == 0
            assert len(offered(david)) == 3
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def use_count():
    """How many times each exercise and template was used: one's own, and the shared ones."""
    url = "http://localhost:8802"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8802"}
        browser, errors = p.chromium.launch(args=["--no-proxy-server"]), []

        def start(**settings):
            server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env={**env, **settings})
            wait_until_ready(server, url)
            return server

        def phone(language="fr-FR"):
            page = browser.new_context(viewport={"width": 320, "height": 700}, locale=language).new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            return page

        def library(page, templates=False):
            sent(go_home(page))
            ready(page, url)
            (open_templates if templates else open_library)(page)
            page.wait_for_timeout(200)

        def use(page, name):
            """Of the first row with this name."""
            return page.locator(".page button", has_text=name).locator(".usage").first.inner_text()

        def pick(page, *names):
            """Add exercises to the open session."""
            for name in names:
                page.click("text=+ Exercice type")
                page.locator(".exrang > button:first-child", has_text=name).first.click()
                page.wait_for_selector("#ti")

        data = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
        server = start()
        try:
            # Accounts off: everything is common, and the exact numbers are shown
            a = phone()
            ready(a, url)
            open_library(a)
            assert use(a, "Demi-tours") == "Jamais utilisé"
            assert "Compté depuis le " in a.inner_text("#app")
            a.click("text=+ Nouvel exercice type")
            a.fill("#nm", "Mon exercice")
            a.click("button:text-is('Enregistrer')")
            new_session(a)
            a.click("text=Apnée dynamique")
            a.click("text=Séance vide")
            pick(a, "Mon exercice", "Mon exercice", "Demi-tours")
            a.fill("#ti", "Première")
            sent(a)
            # A duplicate, a launch and its debrief, a template made from it: nothing more
            action(a, "Dupliquer")
            a.fill("#ti", "Copie")
            assert "issu" not in json.dumps(data(a)["seances"][-1]) and "issu" in json.dumps(data(a)["seances"][0])
            action(a, "Enregistrer comme modèle")
            a.fill("#ti", "Mon modèle")
            go_home(a)
            a.locator(".ligne button", has_text="Première").click()
            a.click("#depart button")
            assert "issu" not in json.dumps(data(a)["cours"])
            # An exercise added to a session in progress is a choice: counted once, with the debrief
            a.click("text=Programme")
            a.click("text=+ Ajouter un exercice après celui-ci")
            a.locator(".exrang > button:first-child", has_text="Mon exercice").first.click()
            a.click("text=Retour à la séance >> nth=-1")
            a.click("button:text-is('Fin')")
            a.click("button:text-is('Sûr ?')")
            a.click("text=Enregistrer le bilan")
            library(a)
            month = a.evaluate("new Date().toLocaleDateString('fr-FR', {month: 'long', year: 'numeric'})")
            assert use(a, "Mon exercice") == f"Utilisé 3 fois. Dernière utilisation : {month}"
            assert use(a, "Demi-tours").startswith("Utilisé 1 fois. ")
            assert use(a, "Introduction") == "Jamais utilisé", "The first exercise of an empty session is not a choice"
            # The words of the count are not searched
            a.fill("#cherche", "fois")
            assert a.locator(".exrang:visible").count() == 0
            a.fill("#cherche", "")
            # Sorting: one list, and the exam tests stay in their groups
            names = lambda: a.locator(".exrang:visible > button:first-child").evaluate_all("l => l.map(x => x.firstChild.textContent)")
            usual = names()
            a.select_option("#tri", "plus")
            most = names()
            assert most[0] == "Mon exercice" and most[1].startswith("Demi-tours") and sorted(most) == sorted(usual)
            assert "Ajouté le" not in use(a, "Mon exercice"), "Added the day the count started"
            a.click("button:text-is('Statique')")
            assert not any(n.startswith("Demi-tours") for n in names())
            a.click("button:text-is('Tous')")
            a.select_option("#tri", "moins")
            assert names()[-1].startswith("Demi-tours") and a.locator("details.fed").count() == 5
            assert a.evaluate("document.documentElement.scrollWidth") <= 320
            a.select_option("#tri", "")
            assert names() == usual

            # Templates: a session made from one counts for it, not for its exercises
            library(a, True)
            a.click("text=Mon modèle")
            a.click("button:text-is('Créer une séance')")
            a.fill("#ti", "Du modèle")
            library(a, True)
            assert use(a, "Mon modèle").startswith("Utilisé 1 fois") and use(a, "Relaxation et statique") == "Jamais utilisé"
            a.click("text=Relaxation et statique")
            a.click("text=Copier dans les miens")
            a.fill("#ti", "Ma copie")
            library(a, True)
            assert use(a, "Relaxation et statique").startswith("Utilisé 1 fois") and use(a, "Ma copie") == "Jamais utilisé"
            library(a)
            assert use(a, "Mon exercice").startswith("Utilisé 3 fois")

            # The export has no link
            open_setting(a, "Mes données")
            path = download(a, "Exporter mes données").path()
            assert "issu" not in Path(path).read_text(encoding="utf-8") and "issu" in json.dumps(data(a))

            # Without a network: the last numbers stay, and the use is sent later
            a.context.set_offline(True)
            edit_row(go_home(a).locator(".ligne", has_text="Du modèle"))
            pick(a, "Mon exercice")
            open_library(a)
            assert use(a, "Mon exercice").startswith("Utilisé 3 fois")
            a.context.set_offline(False)
            library(a)
            assert use(a, "Mon exercice").startswith("Utilisé 4 fois")
        finally:
            server.terminate()
            server.wait()

        # Accounts on: what was counted belongs to the administrator
        settings = {"APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = start(**settings)
        try:
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env={**env, **settings}, capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            david, bob, visitor = phone(), phone(), phone("en-GB")
            david.goto(f"{url}/#code={code}")
            david.fill("#mdp-password", "david's password")
            david.click("text=Enregistrer")
            signed_in(david, "david")
            ready(david, url, ("/api/templates",))
            open_library(david)
            assert use(david, "Mon exercice").startswith("Utilisé 4 fois") and use(david, "Demi-tours").startswith("Utilisé 1 fois. Dernière")

            bob.goto(url)
            bob.evaluate("""async () => { await fetch("/api/account/register", {method: "POST", body: JSON.stringify({name: "bob", password: "bob's password"}),
                headers: {"X-Apnea-Deck": "1", "Content-Type": "application/json"}}) }""")
            ready(bob, url, ("/api/templates",))
            open_library(bob)
            assert use(bob, "Demi-tours") == use(bob, "Introduction") == "Utilisé moins de 5 fois", "Neither 1 nor 0"
            assert bob.locator("text=Mon exercice").count() == 0
            bob.click("button:text-matches('^Demi-tours') >> nth=0")
            bob.click("text=Copier dans les miens")
            bob.fill("#nm", "La copie de Bob")
            bob.click("button:text-is('Enregistrer')")
            assert use(bob, "La copie de Bob") == "Jamais utilisé"
            new_session(bob)
            bob.click("text=Apnée dynamique")
            bob.click("text=Séance vide")
            pick(bob, "Demi-tours", "Demi-tours", "La copie de Bob")
            library(bob)
            assert use(bob, "Demi-tours") == "Utilisé moins de 5 fois" and use(bob, "La copie de Bob").startswith("Utilisé 1 fois. ")
            edit_row(go_home(bob).locator(".ligne").first)
            pick(bob, "Demi-tours")
            library(bob)
            assert use(bob, "Demi-tours") == "Utilisé 5 fois"
            ready(visitor, url, ("/api/templates",))
            open_library(visitor)
            counts = visitor.locator(".usage").all_text_contents()
            assert counts.count("Used 5 times") == 1 and set(counts) == {"Used 5 times", "Used less than 5 times"}, counts
            assert visitor.locator("text=Counted since").count() == 1
            # A visitor's own exercise is not counted, so it has no number
            visitor.click("text=+ New saved exercise")
            visitor.fill("#nm", "Mine")
            visitor.click("button:text-is('Save')")
            assert visitor.locator(".page button", has_text="Mine").locator(".usage").count() == 0
            if os.environ.get("SHOTS"):
                david.screenshot(path=Path(os.environ["SHOTS"], "uses-admin.png"))
                bob.screenshot(path=Path(os.environ["SHOTS"], "uses-account.png"))
            assert not errors, errors
            browser.close()
        finally:
            server.terminate()
            server.wait()


def favourites():
    """Favourite and recent exercises, kept with the account."""
    url = "http://localhost:8803"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8803", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env, capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone(language="fr-FR", **options):
                page = browser.new_context(**{"viewport": {"width": 320, "height": 700}, "locale": language, **options}).new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            def zone(page, name):
                return page.locator(f"[data-zone='{name}'] .exrang:visible > button:first-child").evaluate_all("l => l.map(x => x.firstChild.textContent)")

            def star(page, name, where="Communs"):
                page.locator(f"[data-zone='{where}'] .exrang", has_text=name).first.locator(".etoile").click()

            def pick(page, name, where="Communs"):
                page.click("text=+ Exercice type")
                page.locator(f"[data-zone='{where}'] .exrang", has_text=name).first.locator("button").first.click()
                page.wait_for_selector("#ti")

            def shot(page, name):
                assert page.evaluate("document.documentElement.scrollWidth") <= page.viewport_size["width"], name
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"favourites-{name}.png"))

            kept = lambda page: page.evaluate("JSON.parse(localStorage.getItem('bassin-2')).reperes")
            button = lambda page, name: page.locator(f"button:text-is(\"{name}\")")

            # On a phone without an account: nothing at first, then a star, which does not open the exercise
            a = phone()
            ready(a, url, ("/api/templates",))
            open_library(a)
            assert zone(a, "Favoris") == zone(a, "Récents") == [] and kept(a) == []
            assert a.locator("h2:text-is('Favoris')").count() == 0
            row = a.locator("[data-zone=Communs] .exrang", has_text="Fartlek 50 m").first
            row.scroll_into_view_if_needed()
            before = row.bounding_box()["y"]
            box = row.locator(".etoile").bounding_box()
            assert box["width"] >= 52 and box["height"] >= 52
            row.locator(".etoile").click()
            assert abs(row.bounding_box()["y"] - before) < 3, "The row does not move under the thumb"
            assert zone(a, "Favoris") == ["Fartlek 50 m"] and a.locator(".page h2").first.inner_text() != "Fartlek 50 m"
            label = row.locator(".etoile").get_attribute("aria-label")
            assert label == "Retirer des favoris\u00a0: Fartlek 50 m", label
            assert row.locator(".etoile").evaluate("x => x === document.activeElement")
            assert kept(a) == [{"id": "moi", "fav": [kept(a)[0]["fav"][0]], "rec": []}] and kept(a)[0]["fav"][0].startswith("type-"), "Only the identifier"

            # An exam test too, under its folded line
            a.click("summary:has-text('Épreuves AIDA')")
            star(a, "Examen AIDA")
            assert len(zone(a, "Favoris")) == 2 and a.locator("details[open]").count() == 1
            # The search and the filters apply to the favourites
            a.fill("#cherche", "fartlek")
            assert zone(a, "Favoris") == ["Fartlek 50 m"]
            a.fill("#cherche", "introduction")
            assert zone(a, "Favoris") == [] and a.locator("h2:text-is('Favoris'):visible").count() == 0
            a.fill("#cherche", "")
            button(a, "Statique").click()
            assert "Fartlek 50 m" not in zone(a, "Favoris")
            button(a, "Tous").click()

            # Recent: the last five that were chosen, without repeats, nor the favourites
            new_session(a)
            a.click("text=Apnée dynamique")
            a.click("text=Séance vide")
            chosen = ["Demi-tours", "Introduction", "Conclusion", "Fartlek 50 m", "Demi-tours"]
            a.click("text=+ Exercice type")
            others = [n for n in zone(a, "Communs") if n not in chosen and not n.startswith("Examen")][:4]
            shot(a, "choose")
            step_back(a)
            for name in [*chosen, *others]:
                pick(a, name)
            a.click("text=+ Exercice type")
            assert zone(a, "Récents") == [*others[::-1], "Demi-tours"], zone(a, "Récents")
            star(a, others[0], "Récents")
            assert zone(a, "Récents") == [*others[:0:-1], "Demi-tours", "Conclusion"], "The next one takes its place"
            assert others[0] in zone(a, "Favoris")
            # Choosing from the two lists works like the others
            a.locator("[data-zone=Favoris] .exrang > button").first.click()
            a.wait_for_selector("#ti")
            assert a.locator(".carte h3").last.inner_text() == "Fartlek 50 m"
            assert len(kept(a)[0]["rec"]) == 8

            # One's own exercise: favourite, changed, deleted, and brought back by an import
            open_library(a)
            button(a, "+ Nouvel exercice type").click()
            a.fill("#nm", "À moi")
            button(a, "Enregistrer").click()
            star(a, "À moi", "Les miens")
            a.locator("[data-zone=Favoris] .exrang > button", has_text="À moi").click()
            a.fill("#nm", "Encore à moi")
            button(a, "Enregistrer").click()
            assert zone(a, "Favoris")[-1] == "Encore à moi", "The current text"
            shot(a, "library")
            open_setting(a, "Mes données")
            path = download(a, "Exporter mes données").path()
            exported = json.loads(Path(path).read_text(encoding="utf-8"))
            assert exported["reperes"] == kept(a)
            open_library(a)
            a.locator("[data-zone=Favoris] .exrang > button", has_text="Encore à moi").click()
            button(a, "Supprimer cet exercice type").click()
            button(a, "Confirmer").click()
            assert "Encore à moi" not in zone(a, "Favoris") and len(kept(a)[0]["fav"]) == 4
            b = phone()
            ready(b, url)
            open_library(b)
            star(b, "Conclusion")
            for count in ("nouveaux", "0 nouveaux"):
                open_setting(b, "Mes données")
                b.set_input_files("#fic", path)
                b.wait_for_selector(f"text={count}")
                if count == "nouveaux":
                    button(b, "Importer").click()
                    b.wait_for_selector("#accueil")
                    open_library(b)
                    assert zone(b, "Favoris")[0] == "Conclusion" and len(zone(b, "Favoris")) == 5 and zone(b, "Favoris")[-1] == "Encore à moi"

            # With an account: they follow on another phone, and join those chosen before signing in
            def sign_in(page):
                page.goto(url)
                open_settings(page)
                button(page, "Se connecter").click()
                page.fill("#nom", "david")
                page.fill("#mdp-password", "david's password")
                page.click("button[type=submit]")
                signed_in(page, "david")
                ready(page, url, ("/api/templates",))

            c, d = phone(), phone()
            c.goto(f"{url}/#code={code}")
            c.fill("#mdp-password", "david's password")
            c.click("text=Enregistrer")
            signed_in(c, "david")
            ready(c, url, ("/api/templates",))
            open_library(c)
            star(c, "Demi-tours")
            sent(c)
            ready(d, url)
            open_library(d)
            star(d, "Conclusion")
            sign_in(d)
            sent(d)
            open_library(d)
            assert zone(d, "Favoris") == ["Demi-tours", "Conclusion"]
            ready(c, url)
            open_library(c)
            assert zone(c, "Favoris") == ["Demi-tours", "Conclusion"]
            # Offline, then sent
            c.context.set_offline(True)
            star(c, "Demi-tours", "Favoris")
            assert zone(c, "Favoris") == ["Conclusion"]
            c.context.set_offline(False)
            ready(c, url)
            sent(c)
            ready(d, url)
            open_library(d)
            assert zone(d, "Favoris") == ["Conclusion"]

            # Moved to the shared ones and back, then hidden and shown, deleted and restored
            open_library(c)
            button(c, "+ Nouvel exercice type").click()
            c.fill("#nm", "Partagé")
            button(c, "Enregistrer").click()
            star(c, "Partagé", "Les miens")
            c.locator("[data-zone=Favoris] .exrang > button", has_text="Partagé").click()
            button(c, "Mettre dans les communs").click()
            button(c, "Visible par tous, sûr ?").click()
            c.wait_for_selector("text=C'est fait")
            assert "Partagé" in zone(c, "Favoris") and "Partagé" in zone(c, "Communs")

            def manage(name, confirmation="Sûr ?"):
                c.locator("[data-zone=Favoris] .exrang > button", has_text="Partagé").click()
                button(c, name).click()
                if confirmation:
                    button(c, confirmation).click()
                c.wait_for_selector("#cherche")

            manage("Masquer pour tous")
            assert "Partagé" in zone(c, "Favoris"), "Who manages the content still sees it"
            new_session(c)
            c.click("text=Apnée dynamique")
            c.click("text=Séance vide")
            c.click("text=+ Exercice type")
            assert "Partagé" not in zone(c, "Favoris"), "Hidden: skipped"
            open_library(go_home(c))
            manage("Afficher de nouveau", None)
            manage("Supprimer pour tous", "Disparaît pour tous, sûr ?")
            assert "Partagé" not in zone(c, "Favoris")
            c.click("summary:has-text('Exercices supprimés')")
            button(c, "Rétablir pour tous").click()
            c.wait_for_selector("[data-zone=Favoris] .exrang:has-text('Partagé')")
            assert zone(c, "Favoris") == ["Conclusion", "Partagé"], "Back at its place"
            manage("Retirer des communs")
            assert "Partagé" in zone(c, "Favoris") and "Partagé" in zone(c, "Les miens")
            # Signing out leaves nothing for the next person
            sent(go_home(c))
            open_account(c, "david")
            c.click("button:text-is('Se déconnecter')")
            c.wait_for_selector("#accueil")
            assert kept(c) == []

            # Beginner mode has no library, but the same lists to choose from. English, dark, wide window
            choose(a, "#menu", "debutant")
            edit_row(a.locator(".ligne").first)
            a.click("text=+ Exercice type")
            assert zone(a, "Favoris") and zone(a, "Récents")
            e = phone("en-GB", color_scheme="dark", viewport={"width": 1200, "height": 800})
            ready(e, url)
            open_library(e)
            star(e, "Turns", "Shared")
            assert zone(e, "Favourites") and e.locator("[data-zone=Favourites] .etoile").get_attribute("aria-label").startswith("Remove from favourites: ")
            shot(e, "computer")
            assert not errors, errors
            browser.close()
        finally:
            server.terminate()
            server.wait()


def installation():
    """The button that installs the app, and the steps where the browser has no install window."""
    url = "http://localhost:8804"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8804"}
        browser, errors = p.chromium.launch(args=["--no-proxy-server"]), []
        iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1"
        # What the browser gives when the app can be installed. Its window cannot be shown here.
        offer = """outcome => { const e = new Event("beforeinstallprompt", {cancelable: true}); window.shown = 0;
            e.prompt = async () => { window.shown++ }; e.userChoice = Promise.resolve({outcome}); return dispatchEvent(e) }"""

        def phone(language="fr-FR", **options):
            page = browser.new_context(**{"viewport": {"width": 320, "height": 700}, "locale": language, "accept_downloads": True, **options}).new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            return page

        def steps(page, name="Installer l'application"):
            open_settings(page)
            page.locator("button.rang", has_text=name).click()
            page.wait_for_selector(f"h2:has-text(\"{name}\")")
            assert page.evaluate("document.documentElement.scrollWidth") <= 320
            return page.inner_text(".page")

        empty, apart, menu = "l'application installée commence vide", "Des changements ne sont pas encore envoyés", "Ouvrez le menu du navigateur"
        start = lambda **settings: subprocess.Popen([sys.executable, "-B", str(SERVER)], env={**env, **settings})
        server = start()
        try:
            wait_until_ready(server, url)
            page = phone()
            ready(page, url)
            # Not available: the steps. Nothing about the iPhone
            text = steps(page)
            assert menu in text and "Déjà installée ?" in text and "iPhone" not in text
            # The browser does not show its own message, and the app neither
            assert page.evaluate(offer, "dismissed") is False, "The default message of the browser is stopped"
            go_home(page)
            assert page.evaluate("window.shown") == 0
            # Refused: the steps, and the window is not asked for twice
            text = steps(page)
            assert page.evaluate("window.shown") == 1 and menu in text
            steps(page)
            assert page.evaluate("window.shown") == 1
            # Accepted, then installed: the button leaves
            page.evaluate(offer, "accepted")
            open_settings(page)
            page.click("button.rang:has-text('Installer')")
            page.wait_for_timeout(200)
            assert page.evaluate("window.shown") == 1 and page.locator("#reglages").count() == 1
            page.evaluate("dispatchEvent(new Event('appinstalled'))")
            assert page.locator("button.rang:has-text('Installer')").count() == 0 and page.locator("text=Application installée.").count() == 1

            # In the installed app, and in a page inside another one: no button
            alone = phone()
            alone.add_init_script("const m = matchMedia; window.matchMedia = q => /standalone/.test(q) ? {matches: true} : m.call(window, q)")
            ready(alone, url)
            assert open_settings(alone).locator("button.rang:has-text('Installer')").count() == 0
            frame = phone()
            inside = phone()
            inside.add_init_script("Object.defineProperty(window, 'isSecureContext', {value: false})")
            ready(inside, url)
            assert open_settings(inside).locator("button.rang:has-text('Installer')").count() == 0, "Without HTTPS"
            frame.goto(url + "/health")
            frame.evaluate("""() => { document.body.innerHTML = '<iframe src="/" width="320" height="600"></iframe>' }""")
            inner = frame.frame_locator("iframe")
            inner.locator("#onglets button >> nth=2").click()
            inner.locator("#menu").wait_for()
            assert inner.locator("button.rang:has-text('Installer')").count() == 0

            # iPhone, accounts off: the sessions come from the server
            apple = phone(user_agent=iphone)
            ready(apple, url)
            new_session(apple)
            apple.click("text=Apnée dynamique")
            apple.click("text=Séance vide")
            sent(apple)
            text = steps(apple)
            assert "touchez Partager" in text and menu not in text and empty not in text and apart not in text
            # With a change that was not sent
            apple.context.set_offline(True)
            edit_row(go_home(apple).locator(".ligne").first)
            apple.fill("#ti", "Changed")
            assert apart in steps(apple)
            apple.context.set_offline(False)
            # An iPad says that it is a Mac
            ipad = phone(has_touch=True)
            ipad.add_init_script("Object.defineProperty(navigator, 'platform', {get: () => 'MacIntel'}); Object.defineProperty(navigator, 'maxTouchPoints', {get: () => 5})")
            ready(ipad, url)
            assert "touchez Partager" in steps(ipad)
        finally:
            server.terminate()
            server.wait()

        settings = {"APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = start(APNEA_DECK_DATA=folder + "/accounts", **settings)
        try:
            wait_until_ready(server, url)
            subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env={**env, **settings, "APNEA_DECK_DATA": folder + "/accounts"}, capture_output=True, check=True)
            apple = phone("en-GB", user_agent=iphone, color_scheme="dark")
            ready(apple, url)
            assert "the installed app starts empty" not in steps(apple, "Install the app"), "Nothing to lose yet"
            new_session(apple)
            apple.click("text=Dynamic apnea")
            apple.click("text=Empty session")
            text = steps(apple, "Install the app")
            assert "the installed app starts empty" in text and "sign in again" not in text
            if os.environ.get("SHOTS"):
                apple.screenshot(path=Path(os.environ["SHOTS"], "install-iphone.png"))
            assert json.loads(Path(download(apple, "Export my data").path()).read_text())["seances"]
            apple.evaluate("""async () => { await fetch("/api/account/register", {method: "POST", body: JSON.stringify({name: "bob", password: "bob's password"}),
                headers: {"X-Apnea-Deck": "1", "Content-Type": "application/json"}}) }""")
            ready(apple, url)
            signed_in(apple, "bob")
            sent(apple)
            text = steps(apple, "Install the app")
            assert "sign in again" in text and "starts empty" not in text and "not been sent" not in text
            # Beginner mode has the same settings
            choose(apple, "#menu", "debutant")
            apple.click("button:text-is('Settings')")
            assert apple.locator("button.rang:has-text('Install the app')").count() == 1
            assert not errors, errors
            browser.close()
        finally:
            server.terminate()
            server.wait()


# Text cut by its box, fields wider than the page, and words broken in the middle
CUT = """() => { const l = [], seen = e => e.checkVisibility({visibilityProperty: true}) && !e.closest("#fiche");
    if (document.documentElement.scrollWidth > innerWidth) l.push("sideways: " + document.documentElement.scrollWidth);
    for (const e of document.querySelectorAll("button, h1, h2, h3, p, small, label, summary, li, .ligne, .deux, .pas, .carte, input:not([type=checkbox]), select"))
        if (seen(e)) { const b = e.getBoundingClientRect(); if (b.right > innerWidth + 1 || b.left < -1) l.push("outside: " + e.textContent.slice(0, 40));
            if (e.matches("button, summary, h1") && e.scrollWidth > e.clientWidth + 1 && e.clientWidth) l.push("cut: " + e.textContent.slice(0, 40)) }
    const walk = document.createTreeWalker(document.querySelector("#app"), NodeFilter.SHOW_TEXT), range = document.createRange();
    for (let n; n = walk.nextNode();) if (n.parentElement.closest("button, h1, h2, h3, summary, .rang") && seen(n.parentElement))
        for (const m of n.data.matchAll(/[\\p{L}]{2,}/gu)) { range.setStart(n, m.index); range.setEnd(n, m.index + m[0].length);
            if (new Set([...range.getClientRects()].map(r => Math.round(r.top))).size > 1) l.push("broken: " + m[0]) }
    return l }"""


def text_size():
    """The text size changes everything but the live session and the printed sheet."""
    url = "http://localhost:8805"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8805"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors, problems = [], []
            size = lambda page, selector="body": page.evaluate("s => getComputedStyle(document.querySelector(s)).fontSize", selector)
            button = lambda page, name: page.locator(f"button:text-is(\"{name}\")")
            source = """# {} | 12:00-13:00, statique, niveaux AP
## Échauffement progressif | 10
Calme
! Jamais seul
> 2 x 1:00 récup 0:30
## Récupération active | 30"""

            def phone(text, **options):
                page = local_page(browser, errors, clock=True, **{"viewport": {"width": 320, "height": 640}, **options})
                page.clock.set_fixed_time("2027-03-02T12:00:00")
                page.goto(url)
                if text:
                    choose(page, "#taille", text)
                return page

            # It applies at once, and is kept on this phone, even without a network
            page = phone("")
            assert open_settings(page).input_value("#taille") == "" and size(page) == "18px" and size(page, "h1") == "22.08px"
            page.select_option("#taille", "tresgrand")
            assert size(page) == "25.2px" and "L'écran de séance et la fiche imprimée ne changent pas." in page.inner_text(".page")
            page.reload()
            assert size(page) == "25.2px" and open_settings(page).input_value("#taille") == "tresgrand"
            assert page.evaluate("Object.keys(JSON.parse(localStorage.getItem('bassin-2')))").count("taille") == 0, "Not sent to the other phones"
            page.evaluate("localStorage.setItem('bassin-taille', '<b>')")
            page.reload()
            assert size(page) == "18px"
            blocked = local_page(browser, errors)
            blocked.add_init_script("Storage.prototype.setItem = Storage.prototype.getItem = () => { throw new Error('blocked') }")
            blocked.goto(url)
            open_settings(blocked).select_option("#taille", "grand")
            assert abs(float(size(blocked)[:-2]) - 21.6) < .01, "Kept until the page is closed"

            def tour(page, name):
                """Every page outside a session."""
                def check(where):
                    problems.extend((name, where, x) for x in page.evaluate(CUT))
                    if os.environ.get("SHOTS"):
                        page.screenshot(path=Path(os.environ["SHOTS"], f"size-{name}-{where}.png"), full_page=page.viewport_size["width"] < 700)
                english = page.evaluate("document.documentElement.lang") == "en"
                t = lambda fr, en: en if english else fr
                check("empty")
                paste_page(page)
                page.fill("#imp", source.format("Apnée progressive"))
                page.click("button:text-matches('^(Ajouter|Add)$')")
                for block in page.locator("details.pli > summary").all():
                    block.click()
                check("edit")
                page.locator(".carte .ouvre").first.click()
                check("exercise")
                step_back(page)
                view(page)
                page.click("#actions [aria-expanded=false]")
                check("session")
                page.click(PRINT)
                check("print")
                step_back(page)
                go_home(page)
                new_session(page)
                check("new")
                page.click(t("text=Apnée statique", "text=Static apnea"))
                check("templates to choose")
                go_home(page)
                button(page, t("Nouveau cycle", "New cycle")).click()
                check("cycle")
                go_home(page)
                check("home")
                page.click(".bande button")
                for block in page.locator("details > summary").all()[1:]:
                    block.click()
                check("help")
                open_library(page)
                page.locator(".etoile").first.click()
                page.evaluate("scrollTo(0, 0)")
                check("library")
                page.locator("[data-zone] .exrang > button").first.click()
                check("shared exercise")
                open_templates(page)
                check("templates")
                open_settings(page)
                check("settings")
                open_setting(page, t("Mes données", "My data"))
                check("data")
                open_setting(page, t("Installer", "Install"))
                check("install")
                choose(page, "#menu", "debutant")
                check("beginner")

            for text in ("grand", "tresgrand"):
                for language in ("fr-FR", "en-GB"):
                    tour(phone(text, locale=language), f"{text}-{language[:2]}")
            tour(phone("tresgrand", viewport={"width": 1000, "height": 700}, color_scheme="dark"), "computer")
            tour(phone("tresgrand", viewport={"width": 740, "height": 360}), "sideways")
            assert not problems, "\n".join(map(str, problems))

            # The same places, sizes, fonts, colours and texts in the three sizes: the session, its programme, the incident screen, the sheet and its files
            def same(text):
                page = phone(text, color_scheme="light")
                shots = {}
                look = lambda: page.evaluate("""[...document.querySelectorAll("body, body *:not(script, #fiche, #fiche *)")].map(e => { const b = e.getBoundingClientRect(), s = getComputedStyle(e);
                    return [e.tagName, b.x + scrollX, b.y + scrollY, b.width, b.height, s.fontSize, s.lineHeight, s.padding, s.margin, s.color, s.backgroundColor, s.display, e.children.length ? "" : e.textContent].join("|") })""")
                paste(page, source.format("Pareil"))
                show_print(page)
                shots["sheet"] = page.evaluate("[...document.querySelectorAll('#fiche *')].map(e => { const b = e.getBoundingClientRect(), s = getComputedStyle(e); return [b.width, b.height, s.fontSize, s.lineHeight] })")
                shots["pdf"] = Path(download(page, "Télécharger en PDF").path()).read_bytes()
                shots["word"] = Path(download(page, "Télécharger en Word").path()).read_bytes()
                page.emulate_media(media="print")
                shots["print"] = [x[:3] for x in page.evaluate("[...document.querySelectorAll('#fiche *')].map(e => { const b = e.getBoundingClientRect(); return [b.width, b.height, getComputedStyle(e).fontSize] })")]
                page.emulate_media(media="screen")
                step_back(page)
                launch(page)
                shots["session"] = look()
                page.click("text=Objectifs")
                shots["goals"] = look()
                page.click("text=Incident")
                shots["incident"] = look()
                page.click("text=Fermer")
                page.click(".bas button:first-child")
                shots["programme"] = look()
                page.click("text=+ Ajouter un exercice après celui-ci")
                assert size(page) == "18px"
                page.reload()
                assert size(page) == "18px", "Also when the page opens in a session"
                page.click("button:text-is('Fin')")
                page.click("button:text-is('Sûr ?')")
                assert page.locator("h2:text-is('Bilan de la séance')").count() == 1
                assert float(size(page)[:-2]) == {"": 18, "grand": 21.6, "tresgrand": 25.2}[text], "The debrief follows the setting"
                problems.extend((text, "debrief", x) for x in page.evaluate(CUT))
                return shots

            usual = same("")
            for text in ("grand", "tresgrand"):
                other = same(text)
                for k in usual:
                    changed = [x for x in zip(usual[k], other[k]) if x[0] != x[1]]
                    assert usual[k] == other[k], (text, k, len(usual[k]), len(other[k]), changed[:5])
            assert not problems, "\n".join(map(str, problems))
            assert not errors, errors
            browser.close()
        finally:
            server.terminate()
            server.wait()


def navigation():
    """Back button of the phone, tabs, and the three layouts."""
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        url = "http://localhost:8793"
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env={**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8793"})
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = browser.new_context(viewport={"width": 320, "height": 700}, locale="fr-FR", timezone_id="Europe/Paris").new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            title = lambda: page.locator(".page:not(#accueil) > .bande h1, .page > h2").first.inner_text()
            db = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            wide = lambda: page.evaluate("document.documentElement.scrollWidth") > 320
            tabs = lambda: page.locator("#onglets button").all_inner_texts()

            def back():
                page.evaluate("history.back()")
                page.wait_for_timeout(150)

            # First opening, without accounts
            ready(page, url)
            assert tabs() == ["Séances", "Bibliothèque", "Réglages"] and not wide()
            assert page.locator("text=Créer ma première séance").count() and not page.locator("text=Créer un compte").count()
            swimmer = lambda: page.locator(".bande svg").bounding_box()["width"] > 30 and page.locator(".bande button").inner_text() == "Aide"
            assert swimmer(), "The swimmer and the help"
            warning = "Cet outil chronomètre, il ne surveille personne. Il ne remplace ni la sécurité à l'eau ni votre jugement."
            assert warning in page.inner_text("#accueil")
            paste_page(page)
            page.fill("#imp", "# Tuesday | 20:00-21:00, statique\n## Warm-up | 10\n! Watch your buddy\n## Hold | 20\n> 2 x 5:00 récup 1:00")
            page.click("text=Ajouter")
            sent(page)
            go_home(page)

            # The back button does the same as "‹ Retour", several times in a row, then leaves nothing behind on the home page
            edit_row(page.locator(".ligne").first)
            page.locator(".carte .ouvre").last.click()
            assert title() == "Hold"
            for expected in ("Modifier la séance", "Tuesday", "Séances"):
                back()
                assert title() == expected, (title(), expected)
            assert page.evaluate("history.state") is None and page.locator("#accueil").count()
            for number, name in ((1, "Bibliothèque"), (2, "Réglages")):
                tab(page, number)
                assert title() == name and page.locator("#onglets [aria-current]").inner_text() == name and not wide() and swimmer()
                page.click(".bande button")
                assert title() == "Mode d'emploi" and page.locator("#onglets [aria-current]").inner_text() == name
                back()
                assert title() == name, "The help comes back to the tab"
                back()
                assert page.locator("#accueil").count()
            open_settings(page)
            page.reload()
            page.wait_for_selector("#accueil")
            until(page, "!history.state")

            # The swimmer has the same size on every tab
            sizes = set()
            for number in range(3):
                page.click(f"#onglets button >> nth={number}")
                sizes.add(round(page.locator(".bande svg").bounding_box()["width"]))
            assert len(sizes) == 1 and min(sizes) > 30, sizes

            # The edit page: the exercises come soon, rare settings are folded with their values
            go_home(page)
            saved = page.evaluate("localStorage.getItem('bassin-2')")
            edit_row(page.locator(".ligne, #prochaine .ligne").first)
            assert title() == "Modifier la séance" and not page.locator("#np, #bips, #no").first.is_visible()
            assert page.locator(".ouvre").first.bounding_box()["y"] + page.evaluate("scrollY") < 1400
            group = lambda: page.inner_text("#pli-groupe summary small")
            assert "mise en place 2 min" in group() and "3 secondes" in page.inner_text("#pli-sons summary small")
            kinds = page.input_value("#di")
            page.select_option("#di", "dynamique")
            field(page, "#np").fill("6")
            page.fill("#no", "Calme")
            page.click(".niv label:text-is('AP')")
            assert group().startswith("AP, ") and "6 participants" in group() and group().endswith("Calme"), group()
            page.select_option("#di", "statique")
            assert page.locator("#no").is_visible(), "Stays open when the page is drawn again"
            page.select_option("#di", kinds)
            # An exercise opens by its name, and is removed from its page
            steps = lambda: [e["nom"] for e in db()["seances"][0]["ex"]]
            before = steps()
            page.locator(".ouvre").last.click()
            page.fill("#nm", "Autre nom")
            assert not page.locator("text=Copier dans mes exercices types").count() and page.locator("text=enregistrez d'abord vos changements").count()
            back()
            assert steps() == before and title() == "Modifier la séance", "Nothing saved by going back"
            page.locator(".ouvre").last.click()
            page.click("button:text-is('Copier dans mes exercices types')")
            assert db()["biblio"][-1]["nom"] == before[-1]
            page.click("button:text-is('Retirer')")
            page.click("button:text-is('Sûr ?')")
            assert steps() == before[:-1] and title() == "Modifier la séance" and not wide()
            # Without any exercise, there is no session page: the session can still be deleted from here
            while page.locator(".ouvre").count():
                page.locator(".ouvre").first.click()
                page.click("button:text-is('Retirer')")
                page.click("button:text-is('Sûr ?')")
            assert not page.locator("text=Voir la séance").count() and page.locator("text=Supprimer la séance").count()
            page.evaluate("d => localStorage.setItem('bassin-2', d)", saved)
            page.reload()

            # Search in the library: accents do not matter, a folded group opens
            open_library(page)
            page.fill("#cherche", "ECHAUFF")
            assert page.locator(".exrang:visible").count() == 0 and "Aucun exercice trouvé." in page.inner_text("#vide")
            page.fill("#cherche", "aida")
            assert page.locator(".exrang:visible").count() == 6
            page.fill("#cherche", "")
            assert page.locator(".exrang:visible").count() > 6 and not page.locator("details[open]").count() and not page.inner_text("#vide")

            # During a session: no tab, and the back button changes neither the page nor the timer
            go_home(page)
            page.locator(".ligne button").first.click()
            # The start button is in sight without scrolling, above the tabs, and hides nothing at the end of the page
            box = lambda selector: page.locator(selector).bounding_box()
            bottom = lambda selector: box(selector)["y"] + box(selector)["height"]
            for layout in ("debutant", "onglets"):
                page.evaluate("m => localStorage.setItem('bassin-menu', m)", layout)
                page.reload()
                page.locator(".ligne button").first.click()
                for height in (700, 320):
                    page.set_viewport_size({"width": 320, "height": height})
                    page.evaluate("scrollTo(0, 0)")
                    assert 0 < box("#depart button")["y"] and bottom("#pied") <= height + 1, (layout, height)
                    assert layout == "debutant" or bottom("#depart button") <= box("#onglets")["y"] + 1
                    page.evaluate("scrollTo(0, 1e6)")
                    page.wait_for_timeout(100)
                    assert bottom("#horaire > div:last-child") <= box("#pied")["y"], (layout, height)
                    assert not wide()
                page.set_viewport_size({"width": 320, "height": 700})
            # Each exercise unfolds to show what was recorded, several at once, and stays open when a time changes
            lines = page.locator("#horaire details")
            exercises = next(s for s in db()["seances"] if s["titre"] == page.inner_text(".page > h2"))["ex"]
            assert lines.count() == len(exercises) > 1 and not page.locator("#horaire [open]").count()
            page.evaluate("scrollTo(0, 0)")
            for i, exercise in enumerate(exercises):
                assert not lines.nth(i).locator(".detail").is_visible()
                lines.nth(i).locator("summary").click()
                shown = lines.nth(i).locator(".detail").inner_text()
                assert all(x.lstrip("! ") in shown for x in exercise["lignes"]) and exercise["cat"] in shown, shown
                assert lines.nth(i).locator("p[style*='--erreur']").count() == sum(x[0] == "!" for x in exercise["lignes"])
            assert not wide()
            lines.first.locator("summary").press("Enter")
            page.fill("#pd", "10:00")
            assert page.locator("#horaire [open]").count() == len(exercises) - 1 and not lines.first.locator(".detail").is_visible()
            # The warning and the line under the title follow the times
            page.evaluate("scrollTo(0, 0)")
            page.fill("#pd", page.evaluate("new Date(Date.now() + 5 * 36e5).toTimeString().slice(0, 5)"))
            assert bottom(".alerte:has-text('loin de l')") < box("#horaire")["y"]
            assert page.input_value("#pd") in page.locator(".page > p").first.inner_text()
            page.click("text=Caler le début sur maintenant")
            assert not page.locator("text=loin de l'heure").count()
            page.click("text=Démarrer la séance")
            assert not tabs() and not page.locator("#pied").count()
            page.click("text=Étape suivante")
            page.click("#go")
            running = page.evaluate("JSON.parse(localStorage.getItem('bassin-2')).cours.k")
            for _ in range(8):
                back()
                assert page.locator("#live").count() and "Touchez « Fin » pour la terminer." in page.inner_text("#reste")
            assert db()["cours"]["k"] == running and page.inner_text("#temps").startswith("4:"), page.inner_text("#temps")
            page.click("text=Programme")
            assert title() == "Programme" and not tabs()
            back()
            assert page.locator("#live").count()
            page.click("text=Incident")
            back()
            assert page.locator("#urgence").is_visible(), "The instructions stay"
            page.click("text=Fermer")
            page.reload()
            page.wait_for_selector("#live")
            back()
            assert page.locator("#live").count(), "Also after a reload"
            page.click("button:text-is('Fin')")
            page.click("button:text-is('Sûr ?')")
            page.fill("#rem", "Calm")
            back()
            assert page.input_value("#rem") == "Calm", "The debrief stays"
            page.click("text=Enregistrer le bilan")

            # Beginner mode: nothing is lost, and the choice is kept without a network
            page.click("text=Nouveau cycle")
            page.context.set_offline(True)
            page.click("#onglets button >> nth=2")
            page.select_option("#menu", "debutant")
            assert not tabs() and swimmer() and title() == "Réglages"
            page.click("text=‹ Retour")
            page.reload()
            page.wait_for_selector("#accueil")
            shown = page.inner_text("#accueil")
            assert not tabs() and "Nouveau cycle" not in shown and warning in shown and swimmer() and not wide()
            assert page.locator("#bilans").count() and len(db()["cycles"]) == 1, "Hidden, not deleted"
            page.click("text=Nouvelle séance")
            assert not page.locator("text=Coller un texte").count()
            back()
            page.click(".bande button")
            back()
            page.click("text=Tout afficher")
            assert len(tabs()) == 3 and "Nouveau cycle" in page.inner_text("#accueil")
            for other in ("<b>", "page"):  # "page" was a third layout, in the preview only
                page.evaluate("m => localStorage.setItem('bassin-menu', m)", other)
                page.reload()
                page.wait_for_selector("#onglets")
            page.context.set_offline(False)
            assert not errors, errors
        finally:
            server.kill()


def sharing():
    """New version message, link and QR code of a public session, calendar."""
    url = "http://localhost:8798"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8798", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open", "APNEA_DECK_VERSION": "1.0.0"}
        start = lambda: subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        server = start()
        try:
            wait_until_ready(server, url)
            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "alice"], env=env,
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []

            def phone(width=384):
                page = browser.new_context(viewport={"width": width, "height": 800}, locale="fr-FR", timezone_id="Europe/Paris").new_page()
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                ready(page, url)
                return page

            def shot(page, name):
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"{name}.png"), full_page=True)
            alice, visitor = phone(320), phone()
            alice.goto(f"{url}/#code={code}")
            alice.fill("#mdp-password", "alice's password")
            alice.click("text=Enregistrer")
            signed_in(alice, "alice")
            paste(alice, "# Night, pool; 1 | 2030-07-05, 23:30-00:30, statique, my private remark\n## Warm-up | 10\nEasy\n## Sets | 15\n> 2 x 1:00 récup 1:00")
            go_home(alice)
            paste(alice, "# Undated | 12:00-13:00, statique\n## Sets | 15")
            go_home(alice)
            session = lambda: next(s for s in alice.evaluate("JSON.parse(localStorage.getItem('bassin-2')).seances") if s["titre"].startswith("Night"))
            row = lambda page, title: page.locator("#accueil button", has_text=title).first

            # Calendar: nothing without a date
            row(alice, "Undated").click()
            alice.click("#actions [aria-expanded]")
            assert "agenda" not in alice.inner_text("#plus")
            go_home(alice)
            row(alice, "Night").click()
            action(alice, "Ajouter à l'agenda")
            shot(alice, "calendar")
            link = urllib.parse.urlsplit(alice.get_attribute("a.lienbouton", "href"))
            query = {k: v[0] for k, v in urllib.parse.parse_qs(link.query).items()}
            assert link.netloc == "calendar.google.com" and query["text"] == "Night, pool; 1"
            assert query["dates"] == "20300705T213000Z/20300705T223000Z", query
            address = f"{url}/#seance=alice/{session()['id']}"
            assert "- Warm-up : 12 min" in query["details"] and query["details"].endswith(address) and "remark" not in query["details"]
            file = download(alice, "Autre agenda (fichier)")
            assert file.suggested_filename == "2030-07-05-Night-pool-1.ics", file.suggested_filename
            raw = file.path().read_bytes()
            assert all(len(line) <= 75 for line in raw.split(b"\r\n")) and b"\n" not in raw.replace(b"\r\n", b"")
            text = raw.decode().replace("\r\n ", "")
            for expected in ("SUMMARY:Night\\, pool\\; 1", "DTSTART:20300705T213000Z", "DTEND:20300705T223000Z", "UID:" + session()["id"] + "@apnea-deck", address):
                assert expected in text, expected
            assert "remark" not in text and text.count("BEGIN:VEVENT") == 1
            # A cycle: one file, and the sessions without a date are named
            go_home(alice)
            alice.click("text=Nouveau cycle")
            for title in ("Night", "Undated"):
                alice.click("text=Ajouter une séance")
                alice.click(f".pile button:has-text('{title}')")
            action(alice, "Ajouter à l'agenda")
            assert "Sans date, non ajoutées : Undated" in alice.inner_text("#app") and alice.locator("a.lienbouton").count() == 1
            go_home(alice)

            # A private session has to be made public first. Then the code and the link open it, without an account.
            visitor.goto(address)
            visitor.wait_for_selector("text=Cette séance n'est pas disponible.")
            row(alice, "Night").click()
            action(alice, "Partager")
            assert not alice.locator("#qr").count() and "Séance privée" in alice.inner_text("#app")
            alice.click("text=Rendre publique")
            alice.click("text=Visible par tous, sûr ?")
            alice.wait_for_selector("#qr svg")
            shot(alice, "share")
            # Checked once with an independent reader, for every size of code
            box = alice.locator("#qr").bounding_box()
            assert box["width"] >= 280 and box["x"] + box["width"] <= 320, box
            alice.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve() }")
            alice.click("text=Copier le lien")
            assert alice.evaluate("copied") == address
            visitor.goto(address)
            visitor.wait_for_selector("text=Partagée par alice")
            assert "Night" in visitor.inner_text("h2") and "#" not in visitor.evaluate("location.href") and "2030" not in visitor.inner_text("#app")
            # Its creator gets their own session
            alice.goto(address)
            alice.wait_for_selector("#actions")
            # During a session, the link waits
            go_home(visitor)
            paste(visitor, "# Mine | 12:00-13:00, statique\n## Talk | 15")
            launch(visitor)
            visitor.evaluate("a => { location.hash = a }", address.split("#")[1])
            visitor.wait_for_timeout(300)
            assert visitor.locator("#live").count()
            visitor.click("#live button:text-is('Fin')")
            visitor.click("#live button:text-is('Sûr ?')")
            visitor.click("text=Terminer sans bilan")
            visitor.click("button:text-is('Confirmer')")
            visitor.wait_for_selector("text=Partagée par alice")

            # New version: nothing during a session, then a message, and only a tap reloads
            open_settings(alice)
            assert "Version 1.0.0" in alice.inner_text("#version")
            go_home(alice)
            server.kill()
            server.wait()
            env["APNEA_DECK_VERSION"] = "1.1.0"
            server = start()
            wait_until_ready(server, url)
            row(alice, "Undated").click()
            go_home(alice)
            alice.wait_for_selector("#maj")
            shot(alice, "version")
            # Wide window: the message is in the list, beside the session; a shared link opens beside it too
            alice.set_viewport_size({"width": 1366, "height": 800})
            alice.wait_for_selector("#accueil + [data-seance]")
            assert alice.locator("#accueil #maj").count() == 1
            alice.evaluate("a => { location.hash = a }", address.split("#")[1])
            alice.wait_for_selector("#accueil + [data-seance] h2:text-is('Night, pool; 1')")
            assert alice.locator("#accueil #maj").count() == 1 and alice.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if os.environ.get("SHOTS"):
                alice.screenshot(path=Path(os.environ["SHOTS"], "wide.png"))
            alice.set_viewport_size({"width": 320, "height": 800})
            until(alice, "!document.querySelector('#accueil')")
            go_home(alice)
            open_settings(alice)
            assert alice.locator("#maj").count() == 1
            go_home(alice)
            row(alice, "Undated").click()
            assert not alice.locator("#maj").count()
            alice.click("text=Démarrer la séance")
            assert not alice.locator("#maj").count()
            alice.click("#live button:text-is('Fin')")
            alice.click("#live button:text-is('Sûr ?')")
            assert not alice.locator("#maj").count()
            alice.click("text=Enregistrer le bilan")
            with alice.expect_navigation():  # Reading the page while it reloads would fail
                alice.click("text=Recharger")
            until(alice, "document.documentElement.dataset.version === '1.1.0'")
            ready(alice, url)
            assert not alice.locator("#maj").count() and "Bilans (1)" in alice.inner_text("#app")
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def planning():
    """Catching up a delay, carrying over from a debrief, season summary and static table."""
    url = "http://localhost:8799"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env={**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8799"})
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors, timezone_id="Europe/Paris")
            page.clock.install(time="2030-01-08T12:00:00+01:00")
            page.goto(url)
            data = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")

            def shot(name):
                if os.environ.get("SHOTS"):
                    page.screenshot(path=Path(os.environ["SHOTS"], f"{name}.png"), full_page=True)
            row = lambda title: page.locator("#accueil button", has_text=title).first

            # Delay. Twenty minutes late in the first step
            paste(page, """# Late | 12:00-13:30, dynamique
## Intro | 5
## Échauffement | 20
## Turns technique | 12
Easy
## Séries | 15
> 3 x 1:00 récup 1:00
## Statique | 10
> 4 x 1:00 récup 0:30
## Récupération | 5
## Conclusion | 5""")
            launch(page)
            assert page.is_disabled("#ecart")
            page.clock.fast_forward(12 * 60 * 1000)
            until(page, "!document.getElementById('ecart').disabled")
            shot("late")
            page.click("#ecart")
            plans = page.locator("#rattraper button")
            texts = plans.all_inner_texts()
            shot("catch-up")
            assert texts and texts[0].startswith("Raccourcir") and not any(word in " ".join(texts) for word in ("Intro", "Échauffement", "Récupération", "Conclusion")), texts
            before = data()["cours"]["et"]
            gained = int(re.search(r"(\d+) min gagnées", texts[0])[1])
            plans.first.click()
            after = data()["cours"]["et"]
            assert sum(a["min"] for a in before) - sum(a["min"] for a in after) == gained
            for old, new in zip(before, after):
                assert new["min"] == old["min"] or new["nom"] in ("Turns technique", "Séries", "Statique")
                assert new["ch"] == old["ch"] and new["min"] >= new["mep"] + 3
            page.click("text=Annuler ce changement")
            assert data()["cours"]["et"] == before and not page.locator("text=Annuler ce changement").count()
            skip = page.locator("#rattraper button", has_text="Passer").first
            name = re.search("« (.+?) »", skip.inner_text())[1]
            skip.click()
            assert next(e for e in data()["cours"]["et"] if e["nom"] == name)["st"] == "passe"
            page.click("text=Annuler ce changement")
            assert data()["cours"]["et"] == before
            # Far too late: what remains is said
            page.clock.fast_forward(60 * 60 * 1000)
            page.click("text=Retour à la séance >> nth=-1")
            page.click("#ecart")
            assert "Il restera" in page.inner_text("#rattraper")
            # Once a changed step has started, no undo
            page.locator("#rattraper button").first.click()
            page.click("text=Retour à la séance >> nth=-1")
            for _ in range(3):
                page.click("text=Étape suivante")
            page.click("text=Programme")
            assert not page.locator("text=Annuler ce changement").count()
            page.click("text=Retour à la séance >> nth=-1")
            page.click("#live button:text-is('Fin')")
            page.click("#live button:text-is('Sûr ?')")
            page.click("text=Terminer sans bilan")
            page.click("button:text-is('Confirmer')")

            # Carry over: a cycle of static and dynamic sessions, and a debrief of the first static one
            noon = page.evaluate("new Date('2029-12-20T12:00').getTime()")
            step = lambda i, name, kind, st="fait", **more: {"id": f"e{i}", "nom": name, "cat": kind, "min": 12, "pmin": 12, "mep": 2, "lignes": ["Easy", "! Watcher"], "ch": None, "st": st, "rd": noon, "rf": noon + 54e4, "dr": 9, **more}
            plan = lambda i, title, disc, **more: {"id": i, "titre": title, "disc": disc, "note": "", "debut": "12:00", "fin": "13:00", "net": 1, "ex": [
                {"id": "x1", "nom": "Intro", "cat": "Autre", "min": 5, "lignes": [], "ch": None}, {"id": "x2", "nom": "Conclusion", "cat": "Autre", "min": 5, "lignes": [], "ch": None}], **more}
            review = lambda i, src, t, steps: {"id": i, "src": src, "titre": "Review", "disc": "statique", "t0": t, "fin": t + 36e5, "k": 0, "note": "Secret remark", "et": steps}
            base = data()
            base.update(cours=None, sync={}, cycles=[{"id": "c1", "titre": "Winter", "but": "", "seances": [{"s": s, "t": 1} for s in ("s1", "d1", "s2", "s3")]}],
                        seances=[plan("s1", "Static one", "statique", faite="2029-12-20"), plan("d1", "Dynamic one", "dynamique"), plan("s2", "Static two", "statique"), plan("s3", "Static three", "statique"),
                                 plan("old", "Old one", "dynamique", faite="2028-08-31"), plan("new", "September", "dynamique", faite="2028-09-01")],
                        bilans=[review("b1", "s1", noon, [step(0, "Intro", "Autre", "passe"), step(1, "Long sets", "Statique", "passe", fait="Secret reason"),
                                                          step(2, "Relax", "Technique", "modifie", fait="Secret change"), step(3, "Rest", "Récupération", "passe"),
                                                          step(4, "Extra", "Statique", "change", aj=True), step(5, "Done", "Statique")])])
            page.evaluate("d => localStorage.setItem('bassin-2', JSON.stringify(d))", base)
            page.evaluate("window.addEventListener('pagehide', e => e.stopImmediatePropagation(), true)")
            page.goto(url + "/?again")
            page.goto(url)
            row("Dynamic one").click()
            assert not page.locator("#reprise .carte").count(), "Not the same type"
            go_home(page)
            row("Static three").click()
            assert not page.locator("#reprise .carte").count(), "Not the next one"
            go_home(page)
            row("Static two").click()
            cards = page.locator("#reprise .carte")
            assert [c.split("\n")[0] for c in cards.all_inner_texts()] == ["Long sets", "Relax"] and "Secret" not in page.inner_text("#app")
            shot("carry-over")
            cards.first.locator("text=Ajouter").click()
            cards.first.locator("text=Ignorer").click()
            assert not cards.count() and "Long sets" in page.inner_text("#horaire")
            s2 = next(s for s in data()["seances"] if s["id"] == "s2")
            assert [e["nom"] for e in s2["ex"]] == ["Intro", "Long sets", "Conclusion"] and s2["repris"] == ["b1/e1", "b1/e2"]
            assert s2["ex"][1]["min"] == 10 and "mep" not in s2["ex"][1] and s2["ex"][1]["lignes"] == ["Easy", "! Watcher"] and "Secret" not in json.dumps(s2)
            action(page, "Dupliquer")
            assert "repris" not in next(s for s in data()["seances"] if s["titre"] == "Static two (copie)")

            # Season: 31 August and 1 September are in two seasons, the debrief gives the real durations
            go_home(page)
            page.click("text=Bilan de saison")
            shot("season")
            assert page.locator("#saison option").all_inner_texts() == ["Saison 2029-2030", "Saison 2028-2029", "Saison 2027-2028"]
            assert page.inner_text("#tete") == "1 séance : 1 en statique, 0 en dynamique"
            themes = page.inner_text("#themes")
            assert "20 décembre 2029" in themes and "Pas encore cette saison" in themes and "18 min" in themes, themes
            page.click("text=Copier le texte")
            assert "Saison 2029-2030" in page.input_value("#tx") and "Secret" not in page.input_value("#tx")
            step_back(page) if page.locator("text=/^‹ /").count() else None
            page.select_option("#saison", "2028")
            assert page.inner_text("#tete") == "1 séance : 0 en statique, 1 en dynamique"
            page.select_option("#saison", "2027")
            assert page.inner_text("#tete").startswith("1 séance")

            # Static table
            go_home(page)
            edit_row(page.locator(".ligne", has_text="Static three"))
            page.click("text=+ Exercice libre")
            page.fill("#nm", "Table")
            page.fill("#mi", "20")
            page.select_option("#ca", "Statique")
            page.select_option("#ty", "series")
            page.click("text=Créer une table")
            page.fill("#tn", "6")
            assert "2:00 / 1:45 / 1:30 / 1:15 / 1:00" in page.inner_text("#table") and not page.locator("#courte").count()
            for first, less, warned in (("0:30", "0", False), ("0:29", "0", True), ("1:00", "0:45", True)):
                page.fill("#tr", first)
                page.fill("#tq", less)
                assert bool(page.locator("#courte").count()) is warned, first
            assert "1:00 / 0:15 / 0:15 / 0:15 / 0:15" in page.inner_text("#table"), "Never zero"
            page.select_option("#ts", "insp")
            for first, less, warned in (("6", "0", False), ("5", "0", True), ("4", "1", True)):
                page.fill("#tr", first)
                page.fill("#tq", less)
                assert bool(page.locator("#courte").count()) is warned, first
            shot("table")
            assert "4 / 3 / 2 / 1 / 1" in page.inner_text("#table"), "Down to one breath"
            page.click("text=Utiliser cette table")
            assert not page.input_value("#ls"), "A short recovery needs a second tap"
            page.click("text=Confirmer cette table")
            lines = page.input_value("#ls").split("\n")
            assert len(lines) == 4 and "Jamais d'hyperventilation, jamais d'apnée sans surveillance" in lines
            # Removed by the user: it stays so, unless the table is made again
            page.fill("#ls", "\n".join(["Mine", *lines[1:]]))
            page.click("text=Créer une table")
            page.click("text=Utiliser cette table")
            assert page.input_value("#ls").split("\n") == ["Mine", *lines[1:], lines[0]]
            page.fill("#ls", "Mine")
            page.click("button:text-is('Enregistrer')")
            made = next(s for s in data()["seances"] if s["id"] == "s3")["ex"][-1]
            assert made["lignes"] == ["! Mine"] and made["ch"] == {"t": "series", "n": 6, "durs": [60] * 1, "repos": [120, 105, 90, 75, 60], "bin": False, "sig": 15}, made
            step_back(page)
            page.click(PRINT)
            assert "Jamais d'hyperventilation, jamais d'apnée sans surveillance." in page.inner_text("#fiche .p2")
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def computer():
    """Wide window: menu on the left, a list and what is open side by side. Below 1000 px, the phone display."""
    url = "http://localhost:8784"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env={**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8784"})
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = local_page(browser, errors, viewport={"width": 1366, "height": 768})
            page.goto(url)
            db = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2'))")
            box = lambda selector: page.locator(selector).first.bounding_box()
            right = lambda selector: box(selector)["x"] + box(selector)["width"]
            opened = lambda: page.inner_text("[data-seance] > h2")
            fits = lambda: page.evaluate("document.documentElement.scrollWidth <= innerWidth")

            def size(width, height=768):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(150)

            # Nothing yet: one page
            assert page.locator("#accueil").count() and not page.locator("[data-seance], .attend").count() and fits()
            page.evaluate("""() => {
                const d = JSON.parse(localStorage.getItem('bassin-2')), day = n => { const t = new Date(Date.now() + n * 864e5); return new Date(t - t.getTimezoneOffset() * 6e4).toISOString().slice(0, 10) };
                const ex = Array.from({length: 8}, (_, i) => ({id: 'e' + i, nom: 'Step ' + i, cat: 'Dynamique', min: 5, lignes: ['Calm']}));
                d.seances = [['Later', 9], ['Next', 2], ...Array.from({length: 12}, (_, i) => ['Other ' + i, 20 + i])].map(([titre, n]) => ({id: titre, titre, enc: '', note: '', debut: '20:00', fin: '21:00', net: 1, disc: 'dynamique', date: day(n), ex: structuredClone(ex)}));
                localStorage.setItem('bassin-2', JSON.stringify(d)) }""")
            page.reload()
            for width in (1000, 1366, 1920):
                size(width)
                assert opened() == "Next" and fits(), width
                assert right("#onglets") <= box("#accueil")["x"] + 1 and right("#accueil") <= box("[data-seance]")["x"] + 1, width
                assert box("#accueil")["y"] == 0 and box("[data-seance]")["y"] == 0, width
                start = box("#depart button")
                assert start["y"] + start["height"] <= 768 and start["x"] >= right("#accueil"), width
            size(1366)

            # Another session, from the keyboard: the list keeps its place, and says which one is open
            page.locator("#accueil [data-s='Other 9']").focus()
            scrolled = page.evaluate("document.getElementById('accueil').scrollTop")
            page.keyboard.press("Enter")
            assert opened() == "Other 9" and scrolled > 0
            assert page.evaluate("document.getElementById('accueil').scrollTop") == scrolled
            assert page.evaluate("document.activeElement.dataset.s") == "Other 9" and page.locator("#accueil [aria-current]").count() == 1
            page.evaluate("history.back()")
            page.wait_for_timeout(200)
            assert opened() == "Next", "Back to the list, with the next session"

            # A narrower window keeps what is open and typed; a phone held sideways has the phone display
            page.click("#accueil [data-s='Later']")
            page.fill("#pd", "19:30")
            page.dispatch_event("#pd", "change")
            size(915, 412)
            assert not page.locator("#accueil").count() and opened() == "Later" and page.input_value("#pd") == "19:30" and fits()
            assert box("#onglets")["y"] > 300 and page.locator("text=‹ Retour").is_visible()
            size(1366)
            assert page.locator("#accueil").count() and opened() == "Later" and page.input_value("#pd") == "19:30"

            # Edit: settings on the left, exercises on the right; then back beside the list, which follows
            page.click("#actions >> text=Modifier")
            assert right("#ti") < box(".ouvre")["x"] and abs(box(".cols > div:first-child")["y"] - box(".cols > div:last-child")["y"]) < 2
            page.fill("#ti", "Renamed")
            size(1100)
            assert page.input_value("#ti") == "Renamed" and fits()
            size(1366)
            step_back(page)
            assert opened() == "Renamed" and "Renamed" in page.inner_text("#accueil [aria-current]")
            action(page, "Supprimer la séance")
            page.click("text=Confirmer la suppression")
            assert opened() == "Next" and "Renamed" not in page.inner_text("#accueil") and len(db()["seances"]) == 13

            # Library: the list keeps its place. A form with changes waiting is left by its own buttons
            page.click("#onglets >> text=Bibliothèque")
            assert page.locator(".attend").count() and fits()
            page.click("text=+ Nouvel exercice type")
            page.fill("#nm", "Mine")
            assert page.locator(".page[inert]").count() == 1 and page.locator("#onglets[inert]").count() == 1
            page.click("button:text-is('Enregistrer')")
            assert db()["biblio"][-1]["nom"] == "Mine" and not page.locator("[inert]").count()
            entry = page.locator(".exrang > button:first-child", has_text="Demi-tours").first
            entry.scroll_into_view_if_needed()
            entry.click()
            assert page.inner_text(".page + .page > h2") == "Demi-tours" and page.locator("#cherche").count() and page.locator("#onglets").count()
            assert entry.is_visible() and right(".page[data-liste]") <= box(".page + .page")["x"] + 1 and fits()
            size(800)
            assert page.locator(".page").count() == 1 and page.inner_text(".page > h2") == "Demi-tours" and not page.locator("#onglets").count()
            size(1366)
            step_back(page)
            page.click("button:text-is('Séances modèles')")
            page.locator(".page[data-liste] .pile button").last.click()
            assert page.locator("text=Créer une séance").is_visible() and page.locator(".page").count() == 2

            # Beginner mode: no menu, the same two columns. Then the timer screen, alone
            choose(page, "#menu", "debutant")
            assert not page.locator("#onglets").count() and box("#accueil")["x"] == 0 and opened() == "Next" and fits()
            page.click("text=Démarrer la séance")
            assert page.locator("#live").count() and not page.locator("#accueil, #onglets, #pied").count()
            assert not errors, errors
        finally:
            server.kill()


def student_display():
    """The display of the students, on the phone that runs the session and on another screen."""
    url = "http://localhost:8815"
    lost, stopped, ended = "Liaison perdue. Suivez l'encadrant.", "Exercice arrêté. Suivez les consignes de l'encadrant.", "Cet affichage est terminé."
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8815"}
        start = lambda: subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        server = start()
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            def device(locale, width, height, script=""):
                page = browser.new_context(viewport={"width": width, "height": height}, locale=locale).new_page()
                page.set_default_timeout(10000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.add_init_script(script)
                return page
            phone = device("fr-FR", 320, 640)
            ready(phone, url)
            paste(phone, """# Secret title | 12:00-13:00, dynamique
## Sets | 10
- Ordinary line
! Un surveillant par apnéiste
> 3 x 1:00 récup 0:30
## Swim | 5
> 3 x 25 m départ 1:00
## Breaths | 5
> 3 x 0:20 inspirations 4
## Talk | 5""")
            launch(phone)
            seconds = lambda page, selector: sum(int(x) * k for x, k in zip(page.inner_text(selector).split(":"), (60, 1)))
            same = lambda: abs(seconds(phone, "#temps, #mtemps") - seconds(tablet, "#scene b")) <= 2
            def shows(text, page=None):
                until(page or tablet, "t => document.getElementById('scene').innerText.includes(t)", arg=text)
            colour = lambda page: page.get_attribute("#scene .cadre", "data-e")
            fits = lambda page: page.evaluate("""() => { const z = document.getElementById('scene');
                return z.scrollHeight <= z.clientHeight + 1 && document.documentElement.scrollWidth <= innerWidth && [z, ...z.children].every(e => e.scrollWidth <= e.clientWidth + 1) }""")
            def next_step():
                phone.locator(".bas .fort").click()
                if phone.locator(".bas .fort", has_text="sûr").count():
                    phone.locator(".bas .fort").click()

            # Shared by a QR code. The tablet has another language, and a clock one hour ahead
            phone.click("text=Affichage élèves")
            phone.click("text=Sur un autre écran")
            phone.wait_for_selector("#qr svg")
            share = phone.evaluate("JSON.parse(localStorage.getItem('bassin-eleves'))")
            link = f"{url}/#eleves={share['code']}"
            assert share["key"] not in link and share["key"] not in phone.evaluate("localStorage.getItem('bassin-2')")
            tablet = device("en-GB", 1024, 768, "const now = Date.now; Date.now = () => now() + 36e5")
            tablet.goto(link)
            shows("En pause")
            text = tablet.inner_text("body")
            assert "Un surveillant par apnéiste" in text and "Suivez les départs donnés par l'encadrant." in text, text
            assert "Secret" not in text and "Ordinary" not in text and not tablet.locator("button").count()
            assert colour(tablet) == "" and tablet.evaluate("localStorage.getItem('bassin-2')") is None

            # Start, pause, next set: the tablet follows
            step_back(phone)
            phone.click("#go")
            until(tablet, "document.querySelector('#scene .cadre').dataset.e === 'apnee'")
            tablet.wait_for_timeout(1200)
            assert same() and "En pause" not in tablet.inner_text("#scene")
            phone.click("#saut")
            shows("Récupération")
            assert colour(tablet) == "recup" and same()
            phone.click("#go")
            shows("En pause")
            assert colour(tablet) == "" and same()
            # The phone is reloaded: paused, still shared
            phone.click("#go")
            until(tablet, "!document.getElementById('scene').innerText.includes('En pause')")
            phone.reload()
            shows("En pause")
            assert same()
            # A second tab of the same browser used as the other screen does not touch the session
            other = phone.context.new_page()
            other.goto(link)
            shows("En pause", other)
            phone.click("#go")
            shows("Récupération", other)
            until(other, "document.querySelector('#scene .cadre').dataset.e === 'recup'")
            other.close()
            assert phone.inner_text("#go") == "Pause"

            # Incident: nothing but the message. It goes away when the instructions are closed
            phone.click("text=Incident")
            shows(stopped)
            assert not tablet.locator("#scene b").count() and "Sets" not in tablet.inner_text("#scene")
            phone.click("text=Fermer")
            shows("En pause")
            phone.click("#go")

            # Network lost on the phone, then on the tablet, then a restart of the server
            for page in (phone, tablet):
                page.context.set_offline(True)
                shows(lost)
                assert not tablet.locator("#scene b").count()
                page.context.set_offline(False)
                shows("Récupération" if page is phone else "sur 3")
                assert same()
            server.kill()
            server.wait()
            shows(lost)
            server = start()
            wait_until_ready(server, url)
            shows("sur 3")
            tablet.wait_for_timeout(1000)
            assert same()
            tablet.reload()
            shows("sur 3")

            # The reminders of the timer are safety instructions too. The countdown to a start stays neutral
            next_step()
            shows("Ne partir qu'après le signe OK du précédent, même si le chrono sonne.")
            shows("Prochain départ dans")
            phone.click("#go")
            until(tablet, "!document.getElementById('scene').innerText.includes('En pause')")
            assert colour(tablet) == ""
            next_step()
            shows("Respiration calme. Jamais d'hyperventilation.")
            phone.click("#go")
            phone.click("#saut")
            shows("4 inspirations, puis départ")
            next_step()
            shows("Il reste")
            shows("min")

            # On this device, without a network: the controls stay on the normal screen
            phone.context.set_offline(True)
            phone.click("text=Programme")
            phone.locator(".carte.fait >> text=Y revenir").first.click()
            phone.locator(".carte.fait >> text=Sûr ?").first.click()
            phone.click("#go")
            phone.click("text=Affichage élèves")
            phone.click("text=Sur cet appareil")
            assert colour(phone) == "apnee" and phone.locator("#eleves button").all_inner_texts() == ["‹ Retour", "Incident"]
            for width, height in ((320, 568), (568, 320), (390, 844), (844, 390), (768, 1024), (1024, 768)):
                phone.set_viewport_size({"width": width, "height": height})
                phone.wait_for_timeout(100)
                assert fits(phone), (width, height)
            phone.set_viewport_size({"width": 320, "height": 640})
            phone.click("text=Incident")
            shows(stopped, phone)
            phone.click("text=Fermer")
            shows("En pause", phone)
            phone.evaluate("history.back()")
            phone.wait_for_selector("#live")

            # The end of the session closes the other screen, and a wrong code says the same thing
            phone.context.set_offline(False)
            shows("Sets")
            phone.click("text=Fin")
            phone.click("text=Sûr ?")
            shows(ended)
            assert phone.evaluate("localStorage.getItem('bassin-eleves')") is None
            wrong = device("fr-FR", 390, 844)
            wrong.goto(f"{url}/#eleves={'0' * 32}")
            shows(ended, wrong)
            assert not errors, errors
        finally:
            server.kill()
            server.wait()


def late_answer():
    """An answer that left the server before a change was sent does not bring the old version back."""
    url = "http://localhost:8800"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env={**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8800"})
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            errors = []
            page = browser.new_context(viewport={"width": 384, "height": 800}, locale="fr-FR").new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            ready(page, url)
            title = lambda: page.evaluate("JSON.parse(localStorage.getItem('bassin-2')).seances.map(s => s.titre).join()")
            sent = lambda name: until(page, f"fetch('/api').then(r => r.json()).then(d => d.seances.map(s => s.titre).join() === '{name}')")
            paste(page, "# Old | 12:00-13:00, statique\n## Step | 5")
            sent("Old")
            go_home(page)
            page.wait_for_timeout(300)
            # The next answer is read now, and arrives only after the change is saved on the server
            page.evaluate("""() => { const real = window.fetch; window.fetch = async (u, o) => {
                if (o?.method || !/\\/api$/.test(u) || window.late) return real(u, o);
                const answer = await real(u, o); await new Promise(r => { window.late = r }); window.arrived = true; return answer } }""")
            edit_row(page.locator("#accueil .ligne", has_text="Old"))
            page.fill("#ti", "New")
            go_home(page)
            until(page, "!!window.late")
            sent("New")
            page.wait_for_timeout(200)
            page.evaluate("late()")
            page.wait_for_timeout(500)
            assert page.evaluate("arrived") and title() == "New" and "New" in page.inner_text("#accueil"), title()
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def claude():
    """Allow Claude, review what it proposes, then turn off its access. The test plays the part of Claude: nothing goes outside."""
    url, callback, verifier = "http://localhost:8850", "https://claude.ai/api/mcp/auth_callback", "v" * 50
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8850", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_CLAUDE": "1",
               "APNEA_DECK_URL": "https://apnea.example.org"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser = p.chromium.launch(args=["--no-proxy-server"])
            assert provided.read_page(browser) == provided.FILE.read_text(encoding="utf-8"), "Run: python tests/provided.py"
            errors, returns = [], []

            def phone(locale="fr-FR", scheme="light"):
                context = browser.new_context(viewport={"width": 320, "height": 700}, locale=locale, color_scheme=scheme)
                context.set_default_timeout(15000)

                def arrive(route):
                    returns.append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(route.request.url).query)))
                    route.fulfill(body="Claude", content_type="text/html")
                context.route("https://claude.ai/**", arrive)
                page = context.new_page()
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            def shot(page, name):
                assert page.evaluate("document.documentElement.scrollWidth") <= 320, "No sideways scrolling"
                if os.environ.get("SHOTS"):
                    page.screenshot(path=f"{os.environ['SHOTS']}/claude-{name}.png", full_page=True)

            def arrive_from_claude(page):
                page.goto(f"{url}/oauth/authorize?" + urllib.parse.urlencode({
                    "client_id": "claude", "redirect_uri": callback, "response_type": "code", "state": "s", "code_challenge_method": "S256",
                    "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()}))

            def back_to_claude(page):
                page.wait_for_url("https://claude.ai/**")
                return returns.pop()

            def connect(answer):
                body = urllib.parse.urlencode({"grant_type": "authorization_code", "code": answer["code"], "client_id": "claude",
                                               "redirect_uri": callback, "code_verifier": verifier}).encode()
                with opener.open(url + "/oauth/token", body) as r:
                    return json.load(r)["access_token"]

            def tool(token, name, **arguments):
                message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
                with opener.open(urllib.request.Request(url + "/mcp", json.dumps(message).encode(), {"Authorization": "Bearer " + token})) as r:
                    result = json.load(r)["result"]
                return result["content"][0]["text"] if result["isError"] else json.loads(result["content"][0]["text"])

            def session(title, lines=("4 apnées", "! Un surveillant par apnéiste"), **timer):
                return {"titre": title, "disc": "statique", "debut": "21:00", "fin": "22:30", "niv": ["AC"], "ex": [
                    {"nom": "Apnées courtes", "cat": "Statique", "min": 20, "lignes": list(lines), **({"ch": timer} if timer else {})}]}

            def kept(page, kind):
                return page.evaluate("kind => JSON.parse(localStorage.getItem('bassin-2'))[kind]", kind)

            def all_sent(page):
                until(page, "(() => { const d = JSON.parse(localStorage.getItem('bassin-2')); return !d.refus.length && "
                            "d.seances.every(s => d.sync['seances/' + s.id] === JSON.stringify(s)) && d.cycles.every(c => d.sync['cycles/' + c.id] === JSON.stringify(c)) })()")

            code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "david"], env=env,
                                  capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
            a = phone()
            # A phone with data from before this version
            a.goto(url + "/icon.svg")
            a.evaluate("localStorage.setItem('bassin-2', JSON.stringify({seances: [], biblio: [], bilans: [], cours: null, moi: 'Sam', sync: {}}))")
            a.goto(f"{url}/#code={code}")
            a.fill("#mdp-password", "david's password")
            a.click("text=Enregistrer")
            signed_in(a, "david")
            assert "Claude peut aussi lire" not in a.inner_text("#accueil")
            open_account(a, "david")
            assert not a.locator("#claude").count(), "Nothing to turn off yet"

            # Refuse, then allow
            arrive_from_claude(a)
            a.wait_for_selector("text=Autoriser Claude")
            assert "claude=" not in a.url
            assert "david" in a.inner_text(".page") and "claude.ai" in a.inner_text(".page") and "va chez Anthropic" in a.inner_text(".page")
            assert not a.locator("#lis").is_checked()
            shot(a, "allow")
            a.click("button:text-is('Refuser')")
            assert back_to_claude(a) == {"error": "access_denied", "state": "s", "iss": "https://apnea.example.org"}
            arrive_from_claude(a)
            a.click("button:text-is('Autoriser')")
            token = connect(back_to_claude(a))
            assert "not allowed" in tool(token, "list_debriefs")
            # A page that is too old says so
            a.goto(url)
            a.evaluate("sessionStorage.setItem('bassin-claude', JSON.stringify({id: 'old', t: Date.now()}))")
            a.goto(url)
            a.click("button:text-is('Autoriser')")
            a.wait_for_selector("text=Cette demande n'est plus valable")
            a.click("text=/^‹ /")
            a.wait_for_selector("#accueil")
            ready(a, url)
            assert "Claude peut aussi lire ce que vous avez autorisé" in a.inner_text("#accueil")

            # Signed out: sign in first, even by going through another site. The box for the debriefs is ticked
            b = phone("en-GB", "dark")
            arrive_from_claude(b)
            b.wait_for_selector("#nom")
            b.goto("https://claude.ai/elsewhere")
            returns.clear()
            b.goto(url)
            b.fill("#nom", "david")
            b.fill("#mdp-password", "david's password")
            b.click("button[type=submit]")
            b.check("#lis")
            shot(b, "allow-en")
            b.click("button:text-is('Allow')")
            token = connect(back_to_claude(b))
            assert tool(token, "list_debriefs") == {"debriefs": [], "not_shown": 0}
            # Left without an answer: the home page comes back, and does not ask again
            arrive_from_claude(b)
            b.wait_for_selector("text=Allow Claude")
            b.click("text=/^‹ /")
            b.wait_for_selector("#accueil")
            ready(b, url)
            assert b.locator("#accueil").count()
            # Another site cannot open this page with a link to the ordinary address, which can be embedded
            b.goto(url + "/#claude=abc")
            b.wait_for_timeout(300)
            assert not b.locator("#lis").count()

            # A session: shown first, and nothing to start, print or share
            first = tool(token, "propose_session", language="fr", session=session("Proposée", t="series", n=3, durs=[60], repos=[20]))["id"]
            bare = tool(token, "propose_session", language="fr", session=session("Sans consigne", ["4 apnées"]))["id"]
            ready(a, url)
            assert a.inner_text("#relire h2") == "À relire" and a.locator("#relire .rang").count() == 2
            shot(a, "home")
            a.click("#relire >> text=Proposée")
            text = a.inner_text(".page")
            assert "Proposée par Claude. Relisez tout" in text and "Récupération très courte" in text and "Objectifs AC" in text
            assert a.inner_text("#consignes").split("\n")[-1] == "Un surveillant par apnéiste", "The introduction is not from Claude"
            assert "Introduction" in a.inner_text("#toute > .carte >> nth=0")
            buttons = a.locator(".page button").all_inner_texts()
            assert [x for x in buttons if not x.startswith("‹")] == ["J'ai relu cette séance", "Supprimer"], buttons
            assert not a.locator("#depart").count()
            shot(a, "review")
            assert kept(a, "seances") == []
            go_home(a)
            a.click("#relire >> text=Sans consigne")
            assert "Claude n'a écrit aucune consigne de sécurité." in a.inner_text("#consignes") and not a.locator("#courte").count()
            # Corrected by Claude while it is open without a network: the version that was read is kept
            a.context.set_offline(True)
            tool(token, "correct_proposal", language="fr", id=bare, session=session("Corrigée"))
            a.click("text=J'ai relu cette séance")
            a.wait_for_selector("#depart")
            go_home(a)
            a.click("#relire >> text=Proposée")
            a.click("button:text-is('Supprimer')")
            assert a.locator("#toute").count(), "A second tap is needed"
            a.click("button:text-is('Sûr ?')")
            a.wait_for_selector("#accueil")
            assert not a.locator("#relire").count() and len(kept(a, "refus")) == 1
            a.reload()
            assert not a.locator("#relire").count() and a.locator("#accueil >> text=Sans consigne").count()
            a.context.set_offline(False)
            ready(a, url)
            all_sent(a)
            assert [(s["titre"], s["enc"], s["id"], "public" in s) for s in kept(a, "seances")] == [("Sans consigne", "Sam", bare, False)]
            assert tool(token, "list_proposals") == {"proposals": []}
            assert "No proposal" in tool(token, "correct_proposal", language="fr", id=first, session=session("X"))
            # Reviewed, then deleted before the server knows: it does not come back
            tool(token, "propose_session", language="fr", session=session("Vite supprimée"))
            ready(a, url)
            a.click("#relire >> text=Vite supprimée")
            a.context.set_offline(True)
            a.click("text=J'ai relu cette séance")
            a.click("[aria-label='Autres actions']")
            a.click("text=Supprimer la séance")
            a.click("text=Confirmer la suppression")
            a.context.set_offline(False)
            ready(a, url)
            all_sent(a)
            ready(a, url)
            assert not a.locator("#relire").count() and len(kept(a, "seances")) == 1

            # A cycle, reviewed in another order, on two phones, and with one session deleted
            tool(token, "propose_cycle", language="fr", titre="Hiver", but="Progresser", sessions=[session(f"Étape {i}") for i in range(1, 5)])
            ready(a, url)
            ready(b, url)
            assert kept(a, "cycles") == [] and "Hiver" in a.inner_text("#relire")
            assert "To review" in b.inner_text("#relire")
            shot(b, "home-en")
            b.click("#relire >> text=Étape 1")
            shot(b, "review-en")
            assert b.locator(".page button").all_inner_texts()[1:] == ["I have reviewed this session", "Delete"]
            b.context.set_offline(True)
            a.context.set_offline(True)
            b.click("text=I have reviewed this session")
            b.wait_for_selector("#depart")
            go_home(b)
            for title in ("Étape 4", "Étape 2"):
                a.click(f"#relire >> text={title}")
                a.click("text=J'ai relu cette séance")
                a.wait_for_selector("#depart")
                go_home(a)
            b.context.set_offline(False)
            ready(b, url)
            all_sent(b)
            a.context.set_offline(False)
            ready(a, url)
            all_sent(a)
            cycle, = kept(a, "cycles")
            assert [x["s"][-2:] for x in cycle["seances"]] == ["01", "02", "04"] and (cycle["titre"], cycle["but"]) == ("Hiver", "Progresser")
            a.click("#relire >> text=Étape 3")
            a.click("button:text-is('Supprimer')")
            a.click("button:text-is('Sûr ?')")
            a.click("#accueil button:has-text('Hiver')")
            assert a.locator(".carte h3").all_inner_texts() == ["Étape 1", "Étape 2", "Étape 4"]

            # The end of the access
            ready(a, url)
            open_account(a, "david")
            assert "Dernier usage le" in a.inner_text("#claude") and "Avec les bilans" in a.inner_text("#claude")
            shot(a, "account")
            a.click("text=Couper l'accès")
            a.click("text=Claude n'aura plus accès à vos séances, sûr ?")
            until(a, "!document.getElementById('claude')")
            try:
                tool(token, "list_sessions")
                raise AssertionError("The access is still open")
            except urllib.error.HTTPError as error:
                assert error.code == 401
            go_home(a)
            assert "Claude peut aussi lire" not in a.inner_text("#accueil")
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def account_phones(p, url, env, names):
    """A browser, and one signed-in phone for each name. The first one is the administrator."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    browser, errors = p.chromium.launch(args=["--no-proxy-server"]), []
    code = subprocess.run([sys.executable, "-B", str(SERVER), "admin", names[0]], env=env, capture_output=True, text=True, check=True).stdout.split("/#code=")[1].strip()
    for name in names[1:]:
        opener.open(urllib.request.Request(f"{url}/api/account/register", json.dumps({"name": name, "password": "a long password"}).encode(),
                                                         {"X-Apnea-Deck": "1"}, method="POST")).close()

    def phone(name, language="fr-FR", **options):
        page = browser.new_context(**{"viewport": {"width": 320, "height": 700}, "locale": language, "service_workers": "block", **options}).new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        if name == names[0] and code:
            page.goto(f"{url}/#code={code}")
            page.fill("#mdp-password", "a long password")
            page.click("button[type=submit]")
        elif name:
            page.goto(url)
            assert api(page, "login", {"name": name, "password": "a long password"})[0] == 200
            page.reload()
        if name:
            signed_in(page, name)
        return page

    return browser, errors, phone


def api(page, action, body):
    return page.evaluate("""async ([a, b]) => { const r = await fetch("/api/account/" + a, {method: "POST", body: JSON.stringify(b),
        headers: {"X-Apnea-Deck": "1", "Content-Type": "application/json"}}); return [r.status, await r.json()] }""", [action, body])


def picture(page, name):
    assert page.evaluate("document.documentElement.scrollWidth") <= page.viewport_size["width"], f"No sideways scrolling: {name}"
    if os.environ.get("SHOTS"):
        page.screenshot(path=Path(os.environ["SHOTS"], f"{name}.png"), full_page=True)


def shared_sessions():
    """A session shared with chosen accounts: rights, two people at the same time, without a network."""
    url = "http://localhost:8820"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8820", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser, errors, phone = account_phones(p, url, env, ["david", "bob", "carol"])
            db = lambda page: json.loads(page.evaluate("localStorage.getItem('bassin-2')"))
            button = lambda page, name: page.locator(f"button:text-is(\"{name}\")")
            titles = lambda page: sorted(s["titre"] for s in db(page)["seances"])

            def confirm(page, name):
                button(page, name).click()
                button(page, "Sûr ?").click()

            def settled(page):
                ready(page, url)
                sent(page)

            def open_session(page, title):
                page.click(f"#accueil [data-s]:has-text('{title}')")
                page.wait_for_selector("#actions")

            david = phone("david")
            bob, carol = phone("bob"), phone("carol", "en-GB", color_scheme="dark")
            paste(david, "# Soirée | 21:00-22:30\n## Échauffement | 15\n250 m crawl\n## Apnées | 20\n4 apnées\n! Un surveillant par apnéiste\n> 4 x 1:00 récup 1:00")
            david.fill("#da", (date.today() + timedelta(days=3)).isoformat())
            settled(david)
            open_session(david, "Soirée")
            david.click("[aria-label='Autres actions']")
            picture(david, "share-menu")
            button(david, "Partager avec un encadrant").click()
            david.wait_for_selector("text=Identifiant exact")
            assert "adresse e-mail" not in david.inner_text("#acces"), "No account e-mails on this server"
            for who, answer in (("nobody", "Aucun compte ne correspond. Vérifiez l'identifiant."), ("david", "C'est votre compte.")):
                david.fill("#qui", who)
                button(david, "Inviter").click()
                david.wait_for_selector(f"text={answer}")
            david.fill("#qui", "bob")
            button(david, "Inviter").click()
            david.wait_for_selector("text=Invitation envoyée.")
            david.fill("#qui", "Carol")
            david.select_option("#acces select >> nth=0", "1")
            button(david, "Inviter").click()
            david.wait_for_selector("#acces h3:has-text('Carol')")
            picture(david, "share-people")

            # The other person decides
            ready(bob, url)
            assert bob.inner_text("#invitations b") == "david vous propose de partager « Soirée »" and not bob.locator("[data-s]").count()
            picture(bob, "share-invitation")
            button(bob, "Accepter").click()
            bob.wait_for_selector("[data-s]:has-text('Partagée par david')")
            picture(bob, "share-home")
            ready(carol, url)
            button(carol, "Accept").click()
            carol.wait_for_selector("[data-s]:has-text('Shared by david')")

            # View only, offline: run, print, duplicate. The session of the creator is not marked as done
            bob.context.set_offline(True)
            open_session(bob, "Soirée")
            assert not button(bob, "Modifier").count() and button(bob, "Imprimer").count() == 1
            picture(bob, "share-view")
            bob.click("text=Démarrer la séance")
            bob.wait_for_selector("#live")
            bob.click("text=Fin")
            bob.click("text=Sûr ?")
            button(bob, "Enregistrer le bilan").click()
            bob.wait_for_selector("#accueil")
            assert len(db(bob)["bilans"]) == 1 and db(bob)["seances"] == []
            bob.context.set_offline(False)
            settled(bob)
            ready(david, url)
            assert "faite" not in db(david)["seances"][0] and db(david)["bilans"] == []

            # Edit: a draft, sent when it is saved. Two changes at the same time are compared
            open_session(carol, "Soirée")
            button(carol, "Edit").click()
            assert not carol.locator("#onglets").count() and not carol.locator("text=Mark as done").count()
            carol.fill("#ti", "Soirée de Carol")
            picture(carol, "share-edit-en")
            assert titles(david) == ["Soirée"]
            open_session(david, "Soirée")
            button(david, "Modifier").click()
            david.fill("#ti", "Soirée de David")
            settled(david)
            button(carol, "Save").click()
            carol.wait_for_selector("text=The session has changed since you opened it. Compare before saving.")
            assert "Soirée de Carol" in carol.inner_text("#compare") and "Soirée de David" in carol.inner_text("#compare")
            assert carol.locator("#compare li").count() == 2, "Only what differs"
            picture(carol, "share-compare-en")
            button(carol, "Keep my version").click()
            button(carol, "Sure?").click()
            carol.wait_for_selector("h2:text-is('Soirée de Carol')")

            # The creator is told who changed it, and can go back
            ready(david, url)
            open_session(david, "Soirée de Carol")
            assert "Dernier changement par carol" in david.inner_text(".page:not(#accueil)")
            picture(david, "share-last")
            # Changed offline by its creator, and meanwhile by the other person: both are kept, and typing goes on in the copy
            david.context.set_offline(True)
            button(david, "Modifier").click()
            david.fill("#ti", "Hors réseau")
            david.wait_for_timeout(1700)
            button(carol, "Edit").click()
            carol.fill("#ti", "Encore Carol")
            button(carol, "Save").click()
            carol.wait_for_selector("h2:text-is('Encore Carol')")
            david.context.set_offline(False)
            david.wait_for_selector("text=La séance a changé entre-temps. Votre version est gardée à part.")
            field(david, "#no").fill("Suite")
            settled(david)
            assert titles(david) == ["Encore Carol", "Hors réseau (copie)"], titles(david)
            assert {s["titre"]: s["note"] for s in db(david)["seances"]} == {"Encore Carol": "", "Hors réseau (copie)": "Suite"}
            assert david.locator("#gardees button").first.inner_text() == "Hors réseau (copie)"
            picture(david, "share-kept")
            button(david, "Fermer").click()
            settled(david)
            assert not david.locator("#gardees").count() and titles(david) == ["Encore Carol", "Hors réseau (copie)"]

            # The right is removed while the other person writes: their text is not lost
            button(carol, "Edit").click()
            carol.fill("#ti", "Trop tard")
            open_session(david, "Encore Carol")
            david.click("[aria-label='Autres actions']")
            button(david, "Partager avec un encadrant").click()
            david.select_option("#acces .carte:has-text('carol') select", "")
            david.wait_for_selector("text=Enregistré.")
            button(carol, "Save").click()
            carol.wait_for_selector("text=You can no longer change this session.")
            button(carol, "Duplicate into my account").click()
            go_home(carol)
            settled(carol)
            assert titles(carol) == ["Trop tard (copy)"] and len(db(carol)["recues"]) == 1

            # Removed access: gone at the next connection. The person can also leave
            david.locator("#acces .carte:has-text('bob') button").click()
            button(david, "Sûr ?").click()
            until(david, "!document.querySelector('#acces').textContent.includes('bob')")
            bob.context.set_offline(True)
            assert bob.locator("[data-s]").count() == 1
            bob.context.set_offline(False)
            ready(bob, url)
            until(bob, "!document.querySelector('[data-s]')")
            open_session(carol, "Encore Carol")
            carol.click("[aria-label='More actions']")
            button(carol, "Remove from my list").click()
            button(carol, "Sure?").click()
            carol.wait_for_selector("#accueil")
            until(carol, "JSON.parse(localStorage.getItem('bassin-2')).recues.length === 0")

            # Nothing stays on the phone after signing out, and a phone from before sharing starts normally
            bob.evaluate("() => { const d = JSON.parse(localStorage.getItem('bassin-2')); for (const k of ['recues', 'invitations', 'partages', 'versions', 'gardees']) delete d[k]; localStorage.setItem('bassin-2', JSON.stringify(d)) }")
            settled(bob)
            assert db(bob)["recues"] == []

            # A wide window: beside the list
            api(david, "invite", {"id": next(s["id"] for s in db(david)["seances"] if s["titre"] == "Encore Carol"), "who": "carol", "edit": True})
            wide = phone("carol", viewport={"width": 1280, "height": 800})
            ready(wide, url)
            button(wide, "Accepter").click()
            wide.wait_for_selector("#accueil + .page #actions")
            picture(wide, "share-wide")
            button(wide, "Modifier").click()
            wide.fill("#ti", "Autre")
            wide.click("text=‹ Retour")
            wide.wait_for_selector("text=Changements non enregistrés. Quitter ?")
            button(wide, "Quitter sans enregistrer").click()
            wide.wait_for_selector("#accueil + .page h2:text-is('Encore Carol')")
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


def change_log():
    """The log of the changes to the shared content."""
    url = "http://localhost:8821"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        env = {**os.environ, "APNEA_DECK_DATA": folder, "APNEA_DECK_PORT": "8821", "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
        server = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env)
        try:
            wait_until_ready(server, url)
            browser, errors, phone = account_phones(p, url, env, ["david", "bob"])
            david, bob = phone("david"), phone("bob", "en-GB", color_scheme="dark")
            rows = lambda page: page.locator("#journal .rang")
            open_setting(david, "Journal des changements")
            david.wait_for_selector("text=Aucun changement enregistré.")
            # Named with a sentence about the usernames
            go_home(david)
            open_admin(david, "Gérer les comptes")
            david.click("text=Nommer gestionnaire")
            david.wait_for_selector("text=Il verra aussi l'identifiant de ceux qui ont changé les contenus communs.")
            picture(david, "log-name")
            david.click("button:text-is('Sûr ?')")
            david.wait_for_selector("text=Retirer le rôle de gestionnaire")

            step = {"id": "e1", "nom": "Ensemble", "cat": "Statique", "min": 10, "lignes": ["Calme", "! Un encadrant par binôme"], "ch": None, "net": 1, "pour": "statique"}
            template = {"id": "m1", "titre": "Soirée", "note": "", "debut": "20:00", "fin": "21:00", "net": 1, "disc": "statique", "ex": [step]}
            done = lambda page, action, body: (lambda r: r[1] if r[0] == 200 else (_ for _ in ()).throw(AssertionError(r)))(api(page, action, body))
            done(david, "shared", {"action": "add", "kind": "biblio", "id": "e1", "item": step})
            done(david, "shared", {"action": "add", "kind": "modeles", "id": "m1", "item": template})
            done(david, "shared", {"action": "add", "kind": "cyclesmodeles", "id": "c1", "item": {"id": "c1", "titre": "Hiver", "but": "Progresser", "seances": [template]}})
            done(bob, "template", {"id": "cycle-1", "hidden": True})
            done(bob, "template", {"id": "modele-1", "hidden": True})
            done(bob, "exercise", {"id": "type-5", "deleted": True})
            done(bob, "goalstext", {"fr": "", "en": None})
            done(bob, "level", {"code": "AP", "level": {"dist": 60, "autres": "Calme"}})
            # Through the page: the safety page
            ready(bob, url)
            open_setting(bob, "Safety page")
            bob.locator("#sc-en-avant").fill("No hyperventilation\nSlowly")
            bob.click("button:text-is('Save')")
            bob.click("text=Confirm these safety instructions")
            bob.wait_for_selector("text=Texts saved.")

            ready(david, url)
            open_setting(david, "Journal des changements")
            david.wait_for_selector("#journal .rang")
            assert rows(david).count() == 9
            assert "bob, Modifié, Page sécurité" in rows(david).first.inner_text() and "Sécurité" in rows(david).first.inner_text()
            picture(david, "log-list")
            for i in range(9):
                rows(david).nth(i).click()
                david.wait_for_selector("#entree > *")
                picture(david, f"log-entry-{i}")
                david.click("text=/^‹ /")
                david.wait_for_selector("#journal .rang")
            rows(david).first.click()
            david.wait_for_selector("#jsafety")
            text = david.inner_text("#entree")
            assert "Avant l'apnée : Slowly" in text.replace("\u00a0", " ") and "No hyperventilation" in text, text
            david.click("text=/^‹ /")
            david.check("#jsecu")
            until(david, "document.querySelectorAll('#journal .rang').length === 5")
            # English, and more than one page
            for i in range(30):
                done(david, "level", {"code": "AC", "level": {"dist": 100 + i}})
            ready(bob, url)
            open_setting(bob, "Log of changes")
            bob.wait_for_selector("#journal .rang")
            assert rows(bob).count() == 30 and "david, Changed, Goals by level" in rows(bob).first.inner_text()
            bob.click("text=Show more")
            until(bob, "document.querySelectorAll('#journal .rang').length === 39")
            bob.click("#journal .rang:has-text('Hiver')")
            bob.wait_for_selector("#jsafety")
            assert "Soirée, Ensemble: Un encadrant par binôme" in bob.inner_text("#jsafety")
            picture(bob, "log-entry-en")
            bob.click("text=/^‹ /")
            bob.wait_for_selector("#journal .rang")
            assert rows(bob).count() == 39, "What was loaded is still there"
            # Without a network, and without the role
            bob.context.set_offline(True)
            bob.check("#jsecu")
            bob.wait_for_selector("text=Not possible right now")
            bob.context.set_offline(False)
            done(david, "dismiss", {"name": "bob"})
            ready(bob, url)
            open_settings(bob)
            assert not bob.locator("text=Log of changes").count()
            assert not errors, errors
            browser.close()
        finally:
            server.kill()
            server.wait()


TESTS = [shared_sessions, change_log, cycle_templates, suggested_session, use_count, favourites, installation, text_size, sharing, planning, student_display, late_answer, shared, navigation, computer, accounts, mails, identity_provider, estimates, levels, goals_text, printing, sheet_details, safety_page, running_timer, incidents, dark_display, voice, cycles, cycle_of_session, earlier_versions, export_import, instructions, exam_tests, provided_exercises, provided_sessions, content_manager, get_ready, setup_time, live_screen, demo, claude]


def main():
    # Separate servers and browsers, so they run at the same time, without overloading the machine
    with ProcessPoolExecutor(7) as pool:
        for job in [pool.submit(test) for test in TESTS]:
            job.result()
    print("OK")


if __name__ == "__main__":
    main()
