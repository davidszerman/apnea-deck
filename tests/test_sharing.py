"""Tests of the sessions shared with chosen accounts. Run with: python -m unittest discover tests"""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server
from test_server import HEADER, PASSWORD

EXERCISE = {"id": "x1", "nom": "Apnées", "cat": "Statique", "min": 10, "lignes": ["4 apnées", "! Un surveillant par apnéiste"], "ch": None}
SESSION = {"id": "s", "titre": "Statique", "disc": "statique", "enc": "David", "note": "", "debut": "21:00", "fin": "22:30", "net": 1, "date": "2027-02-01",
           "nageurs": 8, "ex": [EXERCISE]}
OWN = {"faite": "2027-02-01", "repris": ["a/b"]}


class SharingTest(test_server.ServerCase):
    settings = {**test_server.AccountsTest.settings, "APNEA_DECK_URL": "https://apnea.example.org", "APNEA_DECK_SMTP_HOST": "localhost",
                "APNEA_DECK_SMTP_FROM": "apnea@example.org"}
    post, admin_code, admin, get = (getattr(test_server.AccountsTest, n) for n in ("post", "admin_code", "admin", "get"))

    def setUp(self):
        super().setUp()
        self.david = self.admin()
        self.bob, self.carol = (self.post("register", {"name": n, "password": PASSWORD})[2] for n in ("bob", "carol"))
        self.put(self.david, SESSION)

    def sql(self, script, *values):
        db = sqlite3.connect(Path(self.folder.name, "apnea-deck.db"), timeout=10)
        found = db.execute(script, values).fetchall()
        db.commit()
        db.close()
        return found

    def address(self, name, address, confirmed=True):
        self.sql(f"INSERT OR REPLACE INTO emails(account, {'address' if confirmed else 'pending'}, lang) SELECT n, ?, 'fr' FROM accounts WHERE name=?", address, name)

    def put(self, cookie, item, seen=None, method="PUT"):
        headers = {**HEADER, "Cookie": cookie, "X-Apnea-Deck-Account": str(self.get(cookie)["account"]["id"]), "X-Apnea-Deck-Language": "fr",
                   **({"X-Apnea-Deck-Version": seen} if seen else {})}
        status, answer = self.request(method, "/api/seances/" + item["id"], item, headers)
        self.assertEqual(status, 200)
        return json.loads(answer)

    def invite(self, who, edit=False, cookie=None, item_id="s"):
        status, answer, _ = self.post("invite", {"id": item_id, "who": who, "edit": edit}, cookie or self.david)
        return answer if status == 200 else answer["error"]

    def accept(self, cookie, accepted=True):
        ref = self.get(cookie)["invitations"][0]["ref"]
        self.assertEqual(self.post("answer", {"ref": ref, "accepted": accepted}, cookie)[0], 200)
        return ref

    def received(self, cookie):
        return self.get(cookie)["received"]

    def sessions(self, cookie=None):
        return {s["id"]: s for s in self.get(cookie or self.david)["seances"]}

    def save(self, cookie, ref, v, **changes):
        return self.post("save", {"ref": ref, "v": v, "item": {**SESSION, **changes}}, cookie)[0]

    def edit(self, **changes):
        """Carol changes the session."""
        r, = self.received(self.carol)
        self.assertEqual(self.save(self.carol, r["ref"], r["v"], **changes), 200)

    def test_rights(self):
        self.put(self.david, {**SESSION, **OWN, "ex": [{**EXERCISE, "issu": "m/biblio/secret"}]})
        self.put(self.david, {"id": "private", "titre": "Private"})
        self.assertEqual(self.invite(" BOB ")["people"][0]["typed"], "BOB")
        self.invite("carol", True)
        self.assertEqual(self.received(self.bob), [], "Nothing before the answer")
        invitation, = self.get(self.bob)["invitations"]
        self.assertEqual({k: v for k, v in invitation.items() if k != "ref"}, {"by": "david", "edit": False, "title": "Statique"})
        view, edit = self.accept(self.bob), self.accept(self.carol)
        self.assertEqual(self.get(self.bob)["invitations"], [])
        r, = self.received(self.bob)
        self.assertEqual(r["session"], SESSION, "No done status, no link, nothing carried over")
        self.assertEqual([(p.get("name"), p["edit"]) for p in self.get(self.david)["sharing"]["s"]["people"]], [("bob", False), ("carol", True)])
        # View only, someone else's access, a visitor, a content manager and an administrator
        self.post("appoint", {"name": "bob"}, self.david)
        for cookie, ref in ((self.bob, view), (self.bob, edit), (self.david, edit), (self.carol, view)):
            self.assertEqual(self.save(cookie, ref, r["v"], titre="Changed"), 403)
        self.assertEqual(self.save("", edit, r["v"]), 401)
        for cookie in (self.bob, self.carol):
            for action, body in (("people", {}), ("access", {"ref": edit, "edit": None}), ("invite", {"who": "bob", "edit": True})):
                self.assertEqual(self.post(action, {"id": "s", **body}, cookie)[0], 404, action)
            self.assertEqual(self.get(cookie)["seances"], [])
            self.assertEqual(self.get(cookie, "/api/versions/seances/s")["items"], [])
        # The one who can edit: what only concerns the creator stays as it is
        self.assertEqual(self.save(self.carol, edit, r["v"], titre="Changed", date="2027-03-01", faite="", public=True, repris=[]), 200)
        self.assertEqual(self.sessions()["s"], {**SESSION, **OWN, "titre": "Changed", "date": "2027-03-01", "ex": [{**EXERCISE, "issu": "m/biblio/secret"}]})
        self.assertEqual(self.get("", "/api/public"), [])
        self.assertEqual(self.get(self.david)["sharing"]["s"]["last"]["by"], "carol")
        self.assertEqual([v["item"]["titre"] for v in self.get(self.david, "/api/versions/seances/s")["items"]][0], "Statique")
        # Changed right, then removed
        access = lambda ref, edit: self.post("access", {"id": "s", "ref": ref, "edit": edit}, self.david)[0]
        v = self.received(self.carol)[0]["v"]
        self.assertEqual((access(edit, False), self.save(self.carol, edit, v, titre="No")), (200, 403))
        self.assertEqual((access(edit, True), self.save(self.carol, edit, v, titre="Yes")), (200, 200))
        self.assertEqual((access(edit, None), self.received(self.carol), access(edit, True)), (200, [], 404))
        # The person gives it back, and can be invited again
        self.assertEqual(self.post("answer", {"ref": view, "accepted": False}, self.bob)[0], 200)
        self.assertEqual(self.received(self.bob), [])
        self.assertIn("people", self.invite("bob"))

    def test_public_too(self):
        self.put(self.david, {**SESSION, "public": True})
        self.invite("carol", True)
        self.accept(self.carol)
        self.edit(titre="Changed")
        for shown in (self.get("", "/api/public")[0]["session"], self.get("", "/api/public/david/s")["session"]):
            self.assertEqual(shown["titre"], "Changed", "Still public")
            self.assertFalse({"date", "nageurs"} & set(shown))

    def test_invitations(self):
        self.address("bob", "Bob@Example.org")
        self.address("carol", "carol@example.org", confirmed=False)
        self.address("david", "david@example.org")
        self.assertEqual(self.invite("DAVID"), "Own account")
        self.assertEqual(self.invite("david@example.org"), "Own account")
        self.assertEqual(self.invite("bob", item_id="unknown"), "No such session")
        self.post("register", {"name": "waiting", "password": PASSWORD})
        self.sql("UPDATE accounts SET active=0 WHERE name='waiting'")
        for unknown in ("nobody", "bo", "nobody@example.org", "carol@example.org", "waiting", "%"):
            self.assertEqual(self.invite(unknown), "No such account", unknown)
        # By address: neither the username nor the address is given, before or after
        people = self.invite("bob@example.ORG", True)
        self.assertEqual([p["typed"] for p in people["people"]], ["bob@example.ORG"])
        self.assertNotIn('"bob"', json.dumps(self.get(self.david)))
        self.assertEqual(self.invite("bob@example.org"), "Already invited")
        # The same person by username: nothing says that it is the same one, and they see one invitation
        self.assertEqual(len(self.invite("bob")["people"]), 2)
        self.assertEqual(len(self.get(self.bob)["invitations"]), 1)
        self.assertNotIn("xample", json.dumps(self.get(self.bob)["invitations"]))
        self.accept(self.bob, False)
        self.assertEqual(self.get(self.bob)["invitations"], [], "Not asked again")
        self.assertEqual(self.sql("SELECT typed FROM shares WHERE state=2"), [(None,)])
        self.assertEqual(self.invite("bob@example.org"), "Refused before")
        self.assertEqual(self.get(self.bob)["invitations"], [])
        self.assertEqual(len(self.get(self.david)["sharing"]["s"]["people"]), 1)
        # One address for two accounts
        self.address("carol", "bob@example.org")
        self.assertEqual(self.invite("bob@example.org"), "Several accounts")
        for _ in range(20):
            last = self.invite("nobody")
        self.assertEqual(last, "Too many tries")
        self.assertEqual(self.invite("carol"), "Too many tries", "Even with the right name")
        self.sql("UPDATE share_tries SET day='2020-01-01'")
        self.assertIn("people", self.invite("carol"))
        for wrong in ({"who": ""}, {"who": 1}, {"edit": None}, {"edit": "yes"}, {"id": None}):
            self.assertEqual(self.post("invite", {"id": "s", "who": "carol", "edit": False, **wrong}, self.david)[0], 400, wrong)
        self.assertEqual(self.post("invite", {"id": "s", "who": "carol", "edit": False})[0], 401)

    def test_ten_people(self):
        for i in range(11):
            self.sql("INSERT INTO accounts(name, created) VALUES(?, '')", f"person{i}")
        answers = [self.invite(f"person{i}") for i in range(11)]
        self.assertEqual([isinstance(a, dict) for a in answers], [True] * 10 + [False])
        self.assertEqual(answers[-1], "Too many people")

    def test_accepted_by_username(self):
        self.address("bob", "bob@example.org")
        self.invite("bob")
        self.accept(self.bob)
        self.assertEqual([p.get("typed") for p in self.invite("bob@example.org")["people"]], [None, "bob@example.org"], "Their address is not confirmed to anyone")
        self.assertEqual(self.get(self.bob)["invitations"], [])

    def test_without_mail_server(self):
        self.address("bob", "bob@example.org")
        self.restart(**test_server.AccountsTest.settings)
        self.assertEqual(self.invite("bob@example.org"), "No such account")
        self.assertFalse(self.invite("bob")["address"])

    def test_end_of_access(self):
        self.invite("bob")
        self.invite("carol", True)
        self.accept(self.bob)
        ref = self.accept(self.carol)
        # Either account deactivated
        self.post("promote", {"name": "carol", "current": PASSWORD}, self.david)
        for name, by in (("bob", self.david), ("david", self.carol)):
            self.assertEqual(self.post("deactivate", {"name": name}, by)[0], 200)
        self.assertEqual((self.received(self.carol), self.save(self.carol, ref, "v")), ([], 403))
        self.post("reactivate", {"name": "david"}, self.carol)
        self.david = self.post("login", {"name": "david", "password": PASSWORD})[2]
        self.assertEqual(len(self.received(self.carol)), 1)
        # Deleted, then restored: private again
        self.put(self.david, SESSION, method="DELETE")
        self.assertEqual(self.received(self.carol), [])
        self.put(self.david, SESSION)
        self.assertEqual((self.received(self.carol), self.get(self.david)["sharing"]), ([], {}))

    def test_nothing_is_overwritten(self):
        self.invite("carol", True)
        self.accept(self.carol)
        r, = self.received(self.carol)
        # The creator changes it first: the other person is told
        v = self.put(self.david, {**SESSION, "titre": "By David"}, r["v"])["v"]
        self.assertEqual(self.save(self.carol, r["ref"], r["v"], titre="By Carol"), 409)
        self.assertEqual((self.sessions()["s"]["titre"], self.get(self.david)["versions"]), ("By David", {"s": v}))
        # The other person changes it while the creator has no network
        self.edit(titre="By Carol")
        self.assertEqual(self.put(self.david, {**SESSION, "titre": "By Carol"}, v)["v"], self.get(self.david)["versions"]["s"], "The same change")
        self.edit(titre="By Carol again", note="Hello")
        offline = {**SESSION, "titre": "Offline", "faite": "2027-02-01", "public": True}
        for _ in range(2):  # The first answer may be lost
            answer = self.put(self.david, offline, v)
        kept = answer["kept"]
        self.assertEqual(kept, {**SESSION, "id": kept["id"], "titre": "Offline (copie)"})
        self.assertEqual(answer["item"], {**SESSION, "titre": "By Carol again", "note": "Hello", "faite": "2027-02-01", "public": True})
        self.assertEqual(self.sessions(), {"s": answer["item"], kept["id"]: kept})
        self.assertEqual(answer["v"], self.get(self.david)["versions"]["s"])
        self.assertEqual(self.get("", "/api/public")[0]["session"]["titre"], "By Carol again", "The copy is private")
        # Up to date again
        self.assertEqual(set(self.put(self.david, {**answer["item"], "titre": "New"}, answer["v"])), {"ok", "v"})
        self.assertNotIn("last", self.get(self.david)["sharing"]["s"])

    def test_done_while_someone_else_changes_it(self):
        self.invite("carol", True)
        self.accept(self.carol)
        self.edit(titre="First")
        v = self.get(self.david)["versions"]["s"]
        self.edit(titre="Second")
        answer = self.put(self.david, {**SESSION, "titre": "First", "faite": "2027-02-01"}, v)
        self.assertEqual((answer["item"]["titre"], answer["item"]["faite"], "kept" in answer), ("Second", "2027-02-01", False))
        self.assertEqual(len(self.sessions()), 1)

    def test_page_from_before_sharing(self):
        self.invite("carol", True)
        self.accept(self.carol)
        self.edit(titre="By Carol")
        for title in ("Old p", "Old page"):
            self.put(self.david, {**SESSION, "titre": title})
        self.assertEqual(sorted(s["titre"] for s in self.sessions().values()), ["By Carol", "Old page (copie)"], "One copy, whatever is typed")

    def test_what_is_sent_is_checked(self):
        self.invite("carol", True)
        self.accept(self.carol)
        r, = self.received(self.carol)
        timers = ({"t": "pause", "dur": 60}, {"t": "libre", "sig": 15}, {"t": "departs", "n": 4, "dur": 60, "recup": 0, "avant": 30},
                  {"t": "series", "n": 2, "durs": [60], "repos": [30], "bin": True}, {"t": "inspirations", "n": 2, "durs": [60], "insp": [3]},
                  {"t": "distances", "n": 2, "dists": [25], "inter": [60]}, {"t": "distances", "n": 2, "dists": [25], "insp": [4], "ecart": 10})
        everything = {**SESSION, "prep": 0, "couloirs": 2, "t25": 30, "niv": ["AP"], "bips": 5, "secu": {"avant": ["Calme"], "notes": []}, "avis": "",
                      "voix": {"departs": True, "reste": [30, 10], "derniere": True, "statique": False},
                      "ex": [{**EXERCISE, "id": f"x{i}", "mep": 1, "ch": timer} for i, timer in enumerate(timers)]}
        self.assertEqual(self.post("save", {"ref": r["ref"], "v": r["v"], "item": {**everything, "secret": 1}}, self.carol)[0], 200)
        self.assertEqual(self.sessions()["s"], everything)
        v = self.received(self.carol)[0]["v"]
        wrong = [{"titre": 1}, {"disc": "x"}, {"debut": "25:00"}, {"date": "2027-02-30"}, {"nageurs": "8"}, {"niv": ["<b>"]}, {"secu": {"x": []}}, {"secu": []},
                 {"voix": 1}, {"ex": []}, {"ex": [1]}, {"ex": [{**EXERCISE, "min": 0}]}, {"ex": [{**EXERCISE, "lignes": [1]}]}]
        wrong += [{"ex": [{**EXERCISE, "ch": ch}]} for ch in (1, {"t": "x"}, {"t": "series", "n": 2, "durs": [60], "repos": []}, {"t": "pause"}, {"t": "departs", "n": True, "dur": 1})]
        for change in wrong:
            self.assertEqual(self.save(self.carol, r["ref"], v, **change), 400, change)
        self.assertEqual(self.sessions()["s"], everything)


if __name__ == "__main__":
    unittest.main()
