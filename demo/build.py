"""Prepare the public demo: the page of the app, without its server, for GitHub Pages.
Run with: python3 demo/build.py OUTPUT_FOLDER [PATH], where PATH is where the demo is served, /apnea-deck/ by default."""
import json
import sys
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
# GitHub Pages does not let a site choose its headers, so the rules are in the page. The demo never calls a server.
CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'"
)


def replace(text, old, new):
    """Stop if the app has changed, rather than publish a broken demo."""
    if text.count(old) != 1:
        sys.exit(f"Found {text.count(old)} times instead of once: {old}")
    return text.replace(old, new)


def build(output, path="/apnea-deck/"):
    output.mkdir(parents=True, exist_ok=True)
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    page = replace(page, '<html lang="fr">', '<html lang="en" data-demo>')
    page = replace(
        page, '<meta charset="utf-8">',
        f'<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{CSP}"><meta name="robots" content="noindex">'
        '<meta name="referrer" content="no-referrer">',
    )
    page = replace(page, "<title>Bord de bassin</title>", "<title>Apnea Deck demo</title>")
    for name in ("manifest.webmanifest", "icon.svg", "sw.js"):
        page = replace(page, f'"/{name}"', f'"{path}{name}"')
    (output / "index.html").write_text(page, encoding="utf-8")

    worker = (STATIC / "sw.js").read_text(encoding="utf-8")
    worker = replace(worker, '"apnea-deck-1"', '"apnea-deck-demo-1"')
    worker = replace(worker, '["/", "/icon.svg", "/manifest.webmanifest"]', json.dumps([path, path + "icon.svg", path + "manifest.webmanifest"]))
    (output / "sw.js").write_text(worker, encoding="utf-8")

    manifest = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    manifest.update(name="Apnea Deck demo", short_name="Apnea demo", start_url=path, scope=path)
    for icon in manifest["icons"]:
        icon["src"] = path + icon["src"].lstrip("/")
    (output / "manifest.webmanifest").write_text(json.dumps(manifest), encoding="utf-8")
    (output / "icon.svg").write_bytes((STATIC / "icon.svg").read_bytes())


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    build(Path(sys.argv[1]), *sys.argv[2:])
