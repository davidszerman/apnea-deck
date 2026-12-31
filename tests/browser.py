"""Browser test: two phones, synchronisation and offline use.
Needs Playwright: pip install playwright && playwright install chromium
Run with: python tests/browser.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = "http://localhost:8765"
SERVER = Path(__file__).resolve().parent.parent / "app" / "server.py"


def stored():
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(URL + "/api") as r:
        return json.load(r)


def main():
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
            assert not errors, errors
            browser.close()
            print("OK")
        finally:
            server.kill()
            server.wait()


if __name__ == "__main__":
    main()
