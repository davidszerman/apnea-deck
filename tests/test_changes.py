"""Tests of the log of the changes to the shared content. Run with: python -m unittest discover tests"""
import json
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server
from test_server import PASSWORD

EXERCISE = {"id": "e", "nom": "Ensemble", "cat": "Statique", "min": 10, "lignes": ["Calme", "! Un encadrant par binôme"], "ch": None}


def two(fr, en, lines=(), lines_en=()):
    return {"cat": "Technique", "min": 15, "pour": "deux", "ch": None, "fr": {"nom": fr, "lignes": list(lines)}, "en": {"nom": en, "lignes": list(lines_en)}}


class ChangesTest(test_server.ServerCase):
    settings = test_server.AccountsTest.settings
    post, admin_code, admin, get, put = (getattr(test_server.AccountsTest, n) for n in ("post", "admin_code", "admin", "get", "put"))

    def setUp(self):
        super().setUp()
        self.david = self.admin()
        self.bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        self.post("appoint", {"name": "bob"}, self.david)

    def log(self, query="", cookie=None):
        return self.get(cookie or self.david, "/api/log" + query)["items"]

    def last(self):
        """The last entry, with its texts."""
        entry = self.log()[0]
        return {**entry, **self.get(self.david, f"/api/log/{entry['n']}")}

    def entries(self):
        return [(e["by"], e["action"], e["kind"]) for e in reversed(self.log())]

    def shared(self, cookie, action, kind="biblio", item_id="e", status=200, **more):
        answer = self.post("shared", {"action": action, "kind": kind, "id": item_id, **more}, cookie)
        self.assertEqual(answer[0], status)

    def version(self, item_id="e"):
        return next(i["v"] for i in self.get(self.david, "/api/templates")["items"] if i["item"]["id"] == item_id)

    def test_shared_content(self):
        self.assertEqual(self.log(), [], "It starts empty")
        self.shared(self.bob, "add", item=EXERCISE)
        entry = self.last()
        self.assertEqual((entry["title"], entry["before"], entry["after"]), ({"": "Ensemble"}, None, EXERCISE))
        self.assertEqual(entry["safety"], {"": [[], [["Ensemble", "Un encadrant par binôme"]]]})
        # A refused change, and one that changes nothing, give no entry
        self.shared(self.david, "change", v="old", item={**EXERCISE, "nom": "X"}, status=409)
        self.shared(self.david, "change", v=self.version(), item=EXERCISE)
        self.assertEqual(len(self.log()), 1)
        # Another line: no safety instruction. Moved: neither
        self.shared(self.david, "change", v=self.version(), item={**EXERCISE, "lignes": ["! Un encadrant par binôme", "Très calme"]})
        self.assertEqual((self.last()["safety"], self.log()[0]["safety"]), ({}, False))
        self.shared(self.bob, "change", v=self.version(), item={**EXERCISE, "lignes": ["! Deux encadrants", "Très calme"]})
        self.assertEqual(self.last()["safety"], {"": [[["Ensemble", "Un encadrant par binôme"]], [["Ensemble", "Deux encadrants"]]]})
        for hidden in (True, True, False, False):
            self.post("template", {"id": "e", "hidden": hidden}, self.bob)
        self.assertEqual((self.last()["action"], self.last()["before"], self.last()["after"]["nom"]), ("show", None, "Ensemble"))
        self.shared(self.bob, "delete", v=self.version())
        self.assertEqual((self.last()["after"], self.last()["title"], self.log()[0]["safety"]), (None, {"": "Ensemble"}, True))
        self.shared(self.david, "restore")
        self.shared(self.david, "take", v=self.version())
        self.assertEqual(self.entries(), [("bob", "add", "biblio"), ("david", "change", "biblio"), ("bob", "change", "biblio"), ("bob", "hide", "biblio"),
                                          ("bob", "show", "biblio"), ("bob", "delete", "biblio"), ("david", "restore", "biblio"), ("david", "take", "biblio")])

    def test_templates(self):
        session = {"id": "m", "titre": "Soirée", "ex": [EXERCISE], "secu": {"avant": ["Calme"]}, "avis": "Jamais seul"}
        self.shared(self.bob, "add", "modeles", "m", item=session)
        everything = [["Ensemble", "Un encadrant par binôme"], ["@avant", "Calme"], ["@avis", "Jamais seul"]]
        self.assertEqual(self.last()["safety"], {"": [[], everything]})
        self.shared(self.bob, "add", "cyclesmodeles", "c", item={"id": "c", "titre": "Hiver", "but": "", "seances": [session]})
        self.assertEqual(self.last()["safety"], {"": [[], [["Soirée, " + everything[0][0], everything[0][1]], *everything[1:]]]})
        self.post("template", {"id": "cycle-1", "hidden": True}, self.bob)
        self.assertEqual((self.last()["kind"], self.last()["title"]), ("cyclesmodeles", {"fr": "Relaxation et statique", "en": "Relaxation and static"}))

    def test_provided_content(self):
        change = lambda **more: self.assertEqual(self.post("exercise", {"id": "type-5", **more}, self.bob)[0], 200)
        change(exercise=two("Virages", "", ["! Calme"]), base=two("X", "X"))
        entry = self.last()
        self.assertEqual((entry["action"], entry["title"]), ("change", {"fr": "Virages", "en": "Virages"}))
        self.assertIn("nom", entry["before"]["fr"], "The text of the page, known by the server")
        self.assertIn(["Virages", "Calme"], entry["safety"]["en"][1], "What is empty takes the text of the other language")
        change(exercise=two("Virages", "", ["! Calme"]), base=two("Y", "Y"))
        self.assertEqual(len(self.log()), 1, "Only what it was made from changed")
        change(deleted=True)
        change(deleted=False)
        change(exercise=None)
        self.assertEqual(self.last()["after"], entry["before"])
        change(exercise=None)
        template = {"disc": "statique", "debut": "20:00", "fin": "21:00", "fr": {"titre": "A", "note": ""}, "en": {"titre": "B", "note": ""}, "ex": [two("E", "F")]}
        self.post("sessiontemplate", {"id": "modele-1", "session": template, "base": template}, self.david)
        self.assertEqual(self.last()["title"], {"fr": "A", "en": "B"})
        self.assertEqual(self.entries(), [("bob", a, "biblio") for a in ("change", "delete", "restore", "reset")] + [("david", "change", "modeles")])

    def test_texts_and_levels(self):
        sheet = lambda fr, en: self.assertEqual(self.post("sheet", {"fr": fr, "en": en}, self.bob)[0], 200)
        sheet({}, {})
        self.assertEqual(self.log(), [])
        sheet({"avant": ["Lentement", "Pas d'hyperventilation"]}, {})
        self.assertEqual(self.last()["safety"], {"fr": [[], [["@avant", "Lentement"]]]})
        sheet({"avant": ["Pas d'hyperventilation", "Lentement"]}, {})
        self.assertEqual((self.last()["action"], self.last()["safety"]), ("change", {}))
        sheet({}, {})
        self.assertEqual(self.last()["action"], "reset")
        goals = lambda fr, en: self.assertEqual(self.post("goalstext", {"fr": fr, "en": en}, self.bob)[0], 200)
        goals(None, None)
        goals("", None)
        self.assertEqual((self.last()["kind"], self.last()["after"]["fr"], list(self.last()["safety"])), ("avis", "", ["fr"]))
        goals(None, None)
        level = lambda code, value: self.assertEqual(self.post("level", {"code": code, "level": value}, self.david)[0], 200)
        before = len(self.log())
        level("AP", {"dist": 60})
        self.assertEqual((self.last()["before"]["dist"], self.last()["after"], self.last()["title"]), (50, {"dist": 60}, {"": "AP"}))
        level("AP", {"dist": 60, "masque": True})
        level("AP", {"dist": 60})
        level("AP", None)
        level("AP", None)
        level("XX", {"dist": 10})
        level("XX", None)
        self.assertEqual([e[1] for e in self.entries()[before:]], ["change", "hide", "show", "reset", "add", "delete"])

    def test_who_reads_it(self):
        carol = self.post("register", {"name": "carol", "password": PASSWORD})[2]
        self.post("names", {"first": "Robert", "last": "Martin"}, self.bob)
        self.shared(self.bob, "add", item=EXERCISE)
        n = self.log()[0]["n"]
        for path in ("/api/log", f"/api/log/{n}"):
            self.assertEqual((self.get(carol, path), self.get("", path)), (403, 403))
            self.assertNotIn("Martin", json.dumps(self.get(self.bob, path)))
        self.assertEqual(self.get(self.david, "/api/log/999"), 404)
        self.shared(carol, "add", item=EXERCISE, status=403)
        # Still readable after the person leaves. Nobody can erase it
        self.post("dismiss", {"name": "bob"}, self.david)
        self.assertEqual(self.get(self.bob, "/api/log"), 403)
        self.post("deactivate", {"name": "bob"}, self.david)
        self.assertEqual([e["by"] for e in self.log()], ["bob"])
        self.assertEqual(self.request("DELETE", f"/api/log/{n}", headers={"X-Apnea-Deck": "1", "Cookie": self.david})[0], 403)

    def test_pages_and_age(self):
        for i in range(35):
            self.post("level", {"code": "AP", "level": {"dist": 100 + i}}, self.david)
        self.shared(self.bob, "add", item=EXERCISE)
        page = self.get(self.david, "/api/log")
        self.assertEqual((len(page["items"]), page["more"], page["items"][0]["kind"]), (30, True, "biblio"))
        rest = self.get(self.david, f"/api/log?before={page['items'][-1]['n']}")
        self.assertEqual((len(rest["items"]), rest["more"]), (6, False))
        self.assertEqual([e["kind"] for e in self.log("?safety=1")], ["biblio"])
        file = Path(self.folder.name, "apnea-deck.db")
        db = sqlite3.connect(file)
        today = datetime.now(timezone.utc)
        for n, age in ((1, 367), (2, 364)):
            db.execute("UPDATE changes SET saved=? WHERE n=?", ((today - timedelta(days=age)).isoformat(timespec="seconds"), n))
        db.commit()
        db.close()
        self.restart(**self.settings)
        self.assertEqual(self.get(self.david, f"/api/log?before={rest['items'][-2]['n'] + 1}")["items"][-1]["n"], 2)
        # Long texts
        long = {"id": "big", "titre": "Long", "ex": [{**EXERCISE, "lignes": [f"Ligne {i} de la consigne" for i in range(6000)]}]}
        self.shared(self.bob, "add", "modeles", "big", item=long)
        for i in range(10):
            self.shared(self.bob, "change", "modeles", "big", v=self.version("big"), item={**long, "titre": f"Long {i}"})
        db = sqlite3.connect(file)
        stored = db.execute("SELECT total(length(before)+length(after)) FROM changes WHERE kind='modeles'").fetchone()[0]
        db.close()
        self.assertLess(stored, len(json.dumps(long)) * 20 / 5)


class AccountsOffTest(test_server.ServerCase):
    def test_no_log(self):
        self.assertEqual(self.request("GET", "/api/log")[0], 404)


if __name__ == "__main__":
    unittest.main()
