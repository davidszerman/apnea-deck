"""What the page provides, for the Claude connector and the log of changes: the server cannot read the page.
Run with: python tests/provided.py, after changing one of them in index.html. The browser test checks that the file is up to date."""
import json
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parent.parent / "app"
FILE = APP / "provided.json"
# The functions of the page are not visible from outside, so a copy of the page gives them
COPY = """window.provided={exercises:origines("fr").map(e=>({id:e.id,...duoFourni(e.id)})),
sessions:SEA(false).map(m=>({id:m.id,...seanceFournie(m.id)})),levels:NIV,
sheet:["fr","en"].map(language=>({language,...FOURNIS[language]})),goalsText:["fr","en"].map(language=>({language,text:avisFourni(language)})),
cycles:CYC(false).map((m,i)=>({id:m.id,fr:{titre:m.titre},en:{titre:CYC(true)[i].titre}}))};
go();
}"""


def read_page(browser):
    content = (APP / "static" / "index.html").read_text(encoding="utf-8")
    assert content.count("\ngo();\n}") == 1, "The end of the page has changed"
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "page.html"
        copy.write_text(content.replace("\ngo();\n}", "\n" + COPY), encoding="utf-8")
        page = browser.new_page()
        page.goto(copy.as_uri())
        found = page.evaluate("JSON.stringify(window.provided)")
        page.close()
    lists = [f' "{kind}": [\n' + ",\n".join("  " + json.dumps(x, ensure_ascii=False) for x in items) + "\n ]"
             for kind, items in json.loads(found).items()]
    return "{\n" + ",\n".join(lists) + "\n}\n"


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch()
        FILE.write_text(read_page(browser), encoding="utf-8")
        browser.close()
