"""README.md and README.fr.md must keep the same structure. Run with: python -m unittest discover tests"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FENCE = re.compile(r"^ *```.*?^ *```", re.M | re.S)
LINK = re.compile(r"\]\(([^)\s]+)\)")


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def shape(text):
    """The kind of each block, in order: heading level, list item, number of table cells, command, image or paragraph."""
    kinds = []
    for line in FENCE.sub("<code>", text).splitlines():
        start = line.strip()
        if not start:
            continue
        if start.startswith("#"):
            kinds.append(start.split(" ")[0])
        elif start.startswith("|"):
            kinds.append(f"table {start.count('|')}")
        elif start.startswith("- "):
            kinds.append("bullet")
        elif re.match(r"\d+\. ", start):
            kinds.append(start.split(" ")[0])
        elif start.startswith(("<code>", "<img")):
            kinds.append(start[:5])
        else:
            kinds.append("text")
    return kinds


def anchors(text):
    """The anchors GitHub gives to the headings."""
    titles = re.findall(r"^#+ (.+)$", FENCE.sub("", text), re.M)
    return {re.sub(r"[^\w\- ]", "", t.lower()).replace(" ", "-") for t in titles}


class ReadmeTest(unittest.TestCase):
    def setUp(self):
        self.en, self.fr = read("README.md"), read("README.fr.md")

    def test_same_structure(self):
        self.assertEqual(shape(self.en), shape(self.fr))

    def test_same_commands_settings_and_images(self):
        for pattern in (FENCE, re.compile(r"APNEA_DECK_\w+"), re.compile(r'src="([^"]+)" width="\d+"')):
            self.assertEqual(sorted(pattern.findall(self.en)), sorted(pattern.findall(self.fr)))

    def test_links(self):
        external = [[l for l in LINK.findall(t) if l.startswith("http")] for t in (self.en, self.fr)]
        self.assertEqual(*external)
        for text in (self.en, self.fr):
            for link in LINK.findall(text) + re.findall(r'src="([^"]+)"', text):
                if link.startswith("#"):
                    self.assertIn(link[1:], anchors(text))
                elif not link.startswith("http"):
                    self.assertTrue((ROOT / link).exists(), link)
        self.assertIn("(README.fr.md)", self.en)
        self.assertIn("(README.md)", self.fr)


if __name__ == "__main__":
    unittest.main()
