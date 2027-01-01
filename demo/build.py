"""Prepare the public demo: the page of the app, without its server, for GitHub Pages.
Run with: python3 demo/build.py OUTPUT_FOLDER [PATH] [--preview]
PATH is where the demo is served: /apnea-deck/ by default, /apnea-deck/preview/ with --preview.
--preview makes the demo of a version in preparation. Both are on the same site, so its name, saved data and
offline copy are its own: trying one never changes the other."""
import argparse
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


def build(output, path, preview=False):
    name = "preview" if preview else "demo"
    output.mkdir(parents=True, exist_ok=True)
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    page = replace(page, '<html lang="fr">', f'<html lang="en" data-demo="{name}">')
    page = replace(
        page, '<meta charset="utf-8">',
        f'<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{CSP}"><meta name="robots" content="noindex">'
        '<meta name="referrer" content="no-referrer">',
    )
    page = replace(page, "<title>Bord de bassin</title>", f"<title>Apnea Deck {name}</title>")
    for file in ("manifest.webmanifest", "icon.svg", "apple-touch-icon.png", "sw.js"):
        page = replace(page, f'"/{file}"', f'"{path}{file}"')
    if preview:
        # Every localStorage key of the app starts with "bassin-"
        page = page.replace('"bassin-', '"preview-bassin-')
    (output / "index.html").write_text(page, encoding="utf-8")

    worker = (STATIC / "sw.js").read_text(encoding="utf-8")
    worker = replace(worker, '"apnea-deck-1"', f'"apnea-deck-{name}-1"')
    worker = replace(worker, '["/", "/icon.svg", "/manifest.webmanifest"]', json.dumps([path, path + "icon.svg", path + "manifest.webmanifest"]))
    (output / "sw.js").write_text(worker, encoding="utf-8")

    manifest = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    manifest.update(name=f"Apnea Deck {name}", short_name=f"Apnea {name}", start_url=path, scope=path)
    for icon in manifest["icons"]:
        icon["src"] = path + icon["src"].lstrip("/")
    (output / "manifest.webmanifest").write_text(json.dumps(manifest), encoding="utf-8")
    for icon in ("icon.svg", *(file.name for file in STATIC.glob("*.png"))):
        (output / icon).write_bytes((STATIC / icon).read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path)
    parser.add_argument("path", nargs="?")
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    build(args.output, args.path or ("/apnea-deck/preview/" if args.preview else "/apnea-deck/"), args.preview)
