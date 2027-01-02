"""Server tests. Run with: python -m unittest discover tests"""
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "app" / "server.py"
HEADER = {"X-Apnea-Deck": "1"}
PASSWORD = "a long password"


class ServerCase(unittest.TestCase):
    settings = {}

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.start(**self.settings)

    def start(self, **settings):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        self.env = env = {**os.environ, "APNEA_DECK_DATA": self.folder.name, "APNEA_DECK_PORT": str(port), **settings}
        process = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env, stdout=subprocess.DEVNULL)
        self.process = process
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        for _ in range(50):
            try:
                self.open(self.url + "/health").close()
                return
            except urllib.error.URLError:
                time.sleep(0.1)
        self.fail("The server did not start")

    def request(self, method, path, body=None, headers=HEADER):
        data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        try:
            with self.open(urllib.request.Request(self.url + path, data=data, method=method, headers=headers)) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read()

    def stored(self):
        return json.loads(self.request("GET", "/api")[1])

    def restart(self, **settings):
        self.process.kill()
        self.process.wait()
        self.start(**settings)


class DisplayTest(ServerCase):
    STATE = {"lang": "fr", "name": "Sets", "safety": ["Calm"], "left": 60}

    def post(self, action, body, headers=HEADER):
        status, answer = self.request("POST", "/api/display/" + action, body, headers)
        return status, json.loads(answer)

    def send(self, key, n=1, state=None, sent=None, clock="a"):
        return self.post("send", {"key": key, "n": n, "sent": int(time.time() * 1000) if sent is None else sent, "clock": clock, "state": state or self.STATE})[0]

    def read(self, code):
        status, answer = self.request("GET", "/api/display/" + code, headers={})
        return json.loads(answer) if status == 200 else status

    def test_display(self):
        new = self.post("new", {})[1]
        key, code = new["key"], new["code"]
        unknown = self.request("GET", "/api/display/" + "0" * 32)
        self.assertEqual(self.request("GET", "/api/display/" + code), unknown)
        timer = {"phase": "Apnée", "rank": "", "note": "", "way": -1, "colour": "apnee", "running": True, "seconds": 12.5, "secret": "x"}
        state = {**self.STATE, "title": "Secret", "enc": "Secret", "timer": timer}
        self.assertEqual(self.send(key, state=state), 200)
        shown = self.read(code)
        self.assertLess(shown["age"], 2)
        self.assertEqual(shown["state"], {"lang": "fr", "name": "Sets", "safety": ["Calm"], "timer": {k: v for k, v in timer.items() if k != "secret"}})
        self.assertEqual(self.send(key, 2, {**self.STATE, "incident": True}), 200)
        self.assertEqual(self.read(code)["state"], {"lang": "fr", "incident": True}, "Nothing else with an incident")
        # An older message that arrives late changes nothing
        self.assertEqual(self.send(key, 1), 200)
        self.assertIn("incident", self.read(code)["state"])
        # The code of the link cannot change the display
        self.assertEqual(self.send(code, 9), 200, "It is the key of another display")
        self.assertIn("incident", self.read(code)["state"])
        self.assertEqual(self.post("stop", {"key": code})[0], 200)
        self.assertIn("incident", self.read(code)["state"])
        # The same link works again after a restart. Nothing was stored
        self.restart()
        self.assertEqual(self.read(code), 404)
        self.assertEqual(self.send(key, 3), 200)
        self.assertEqual(self.read(code)["state"], self.STATE)
        self.assertEqual(self.post("stop", {"key": key})[0], 200)
        self.assertEqual(self.request("GET", "/api/display/" + code), unknown)
        self.assertEqual(self.send(key, 4), 410, "A late message does not open it again")
        self.assertEqual(self.read(code), 404)

    def test_late_message(self):
        new = self.post("new", {})[1]
        now = int(time.time() * 1000) - 3_600_000
        self.send(new["key"], 1, sent=now)
        self.assertLess(self.read(new["code"])["age"], 2, "The clock of the phone may be wrong")
        self.send(new["key"], 2, sent=now - 9000)
        self.assertGreater(self.read(new["code"])["age"], 8, "Held by the network for 9 seconds")
        self.send(new["key"], 3, sent=now - 9000, clock="b")
        self.assertLess(self.read(new["code"])["age"], 2, "The phone woke up with another clock")

    def test_refused(self):
        key = self.post("new", {})[1]["key"]
        self.assertEqual(self.post("new", {}, {})[0], 403)
        timer = {"phase": "", "rank": "", "note": "", "way": 1, "colour": "", "running": True, "seconds": 1}
        for state in ({}, [], "x", {**self.STATE, "name": 1}, {**self.STATE, "safety": "x"}, {**self.STATE, "safety": [1]}, {**self.STATE, "safety": [""] * 101},
                      {**self.STATE, "left": "1"}, {**self.STATE, "left": 1e9}, {**self.STATE, "timer": {**timer, "way": 2}}, {**self.STATE, "timer": {**timer, "colour": "red"}},
                      {**self.STATE, "timer": {**timer, "seconds": True}}, {**self.STATE, "timer": {"way": 1}}):
            self.assertEqual(self.post("send", {"key": key, "n": 1, "sent": 1, "clock": "a", "state": state})[0], 400, state)
        for change in ({"key": "x"}, {"key": None}, {"n": "1"}, {"n": True}, {"sent": -1}, {"clock": 1}):
            self.assertEqual(self.post("send", {"key": key, "n": 1, "sent": 1, "clock": "a", "state": self.STATE, **change})[0], 400, change)
        self.assertEqual(self.post("send", b"{")[0], 400)
        self.assertEqual(self.send(key, state={**self.STATE, "safety": ["x" * 1900] * 12}), 413)

    def test_limits(self):
        for accounts in ("", "1"):
            self.restart(APNEA_DECK_ACCOUNTS=accounts)
            displays = [self.post("new", {})[1] for _ in range(21)]
            self.assertEqual([self.send(d["key"]) for d in displays], [200] * 20 + [429])
            self.assertEqual(self.read(displays[0]["code"])["state"], self.STATE, "Nobody loses their display to a stranger")
            self.post("stop", {"key": displays[5]["key"]})
            self.assertEqual(self.send(displays[20]["key"]), 200, "An ended one leaves its place")

    def test_erased_without_news(self):
        script = """
import sys, time
sys.path.insert(0, sys.argv[1])
import server
state = {"lang": "fr", "name": "a", "safety": [], "left": 1}
def send(key, account):
    server.display_request("send", {"key": key, "n": 1, "sent": 1, "clock": "a", "state": state}, account)
new = [server.display_request("new", {}, None) for _ in range(5)]
for d in new[:4]:
    send(d["key"], {"id": 7})
assert [bool(server.read_display(d["code"])) for d in new[:4]] == [False, True, True, True], "The oldest of the account"
send(new[4]["key"], {"id": 8})
for display in server.displays.values():
    display["seen"] -= 601
assert server.read_display(new[3]["code"]) is None and not server.displays
"""
        subprocess.run([sys.executable, "-B", "-c", script, str(SERVER.parent)], check=True)


class ServerTest(ServerCase):
    def test_version_of_the_page(self):
        def read():
            page = self.request("GET", "/")[1].decode()
            return re.search('<html lang="fr" data-page="([0-9a-f]{16})" data-version="([^"]*)">', page).groups()
        first = read()
        self.assertEqual(first[1], "")
        self.assertEqual(json.loads(self.request("GET", "/api")[1])["page"], first[0])
        self.restart(APNEA_DECK_VERSION='1.7.0"><script>')
        second = read()
        self.assertEqual(second[1], "1.7.0script")
        self.assertNotEqual(first[0], second[0])
        self.restart(APNEA_DECK_ACCOUNTS="1")
        status, body = self.request("GET", "/api")
        self.assertEqual((status, json.loads(body)["page"]), (401, first[0]))

    def test_files(self):
        for path in ("/", "/sw.js", "/manifest.webmanifest", "/icon.svg"):
            self.assertEqual(self.request("GET", path)[0], 200, path)
        for path in ("/server.py", "/../server.py", "/apnea-deck.db"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_icons(self):
        """Each image has the size that is announced, and is served as a PNG."""
        manifest = json.loads(self.request("GET", "/manifest.webmanifest")[1])
        sizes = {icon["src"]: int(icon["sizes"].split("x")[0]) for icon in manifest["icons"] if icon["type"] == "image/png"}
        self.assertEqual(sorted(sizes.values()), [192, 512, 512])
        self.assertEqual([i["src"] for i in manifest["icons"] if i.get("purpose") == "maskable"], ["/icon-maskable-512.png"])
        for path, size in {**sizes, "/apple-touch-icon.png": 180}.items():
            with self.open(self.url + path) as answer:
                content = answer.read()
                self.assertEqual(answer.headers["Content-Type"], "image/png")
            self.assertEqual(content[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual((int.from_bytes(content[16:20]), int.from_bytes(content[20:24])), (size, size), path)

    def test_create_update_delete(self):
        self.assertEqual(self.request("PUT", "/api/seances/a", {"id": "a", "titre": "One"})[0], 200)
        self.assertEqual(self.request("PUT", "/api/seances/a", {"id": "a", "titre": "Two"})[0], 200)
        self.assertEqual(self.stored()["seances"], [{"id": "a", "titre": "Two"}])
        self.assertEqual(self.request("DELETE", "/api/seances/a")[0], 200)
        self.assertEqual(self.stored()["seances"], [])
        self.assertEqual(self.stored()["supprimes"], ["seances/a"])

    def test_refusals(self):
        item = {"id": "a"}
        self.assertEqual(self.request("PUT", "/api/seances/a", item, {})[0], 403)
        self.assertEqual(self.request("PUT", "/api/other/a", item)[0], 403)
        self.assertEqual(self.request("PUT", "/api/seances/b", item)[0], 400)
        self.assertEqual(self.request("PUT", "/api/seances/a", [1])[0], 400)
        self.assertEqual(self.request("PUT", "/api/seances/a", b"{")[0], 400)
        self.assertEqual(self.stored()["seances"], [])

    def test_earlier_versions(self):
        put = lambda kind, item: self.assertEqual(self.request("PUT", f"/api/{kind}/{item['id']}", item)[0], 200)
        read = lambda path: json.loads(self.request("GET", "/api/" + path)[1])
        for title in ("one", "two", "three"):
            put("seances", {"id": "a", "titre": title})
        titles = lambda: [v["item"]["titre"] for v in read("versions/seances/a")["items"]]
        self.assertEqual(titles(), ["two", "one"])
        self.assertIsNone(read("versions/seances/a")["account"])
        put("seances", {"id": "a", "titre": "one"})
        self.assertEqual(titles(), ["three", "two"], "The current version is not listed")
        for kind in ("biblio", "bilans", "modeles", "cycles"):
            put(kind, {"id": "x"})
            self.request("DELETE", f"/api/{kind}/x")
        self.assertEqual(read("deleted")["items"][0]["kind"], "cycles")
        self.request("DELETE", "/api/seances/a")
        last = read("deleted")["items"][0]
        self.assertEqual((last["kind"], last["item"]), ("seances", {"id": "a", "titre": "one"}))
        self.assertEqual(titles(), ["one", "three", "two", "one"])
        put("seances", last["item"])
        self.assertNotIn("seances", [d["kind"] for d in read("deleted")["items"]])
        for number in range(30):
            put("seances", {"id": "a", "titre": str(number)})
        self.assertEqual(len(titles()), 20)
        self.assertEqual(read("versions/seances/unknown")["items"], [])
        for path in ("versions/secret/a", "versions/seances", "versions/seances/a/b", "deleted/a"):
            self.assertEqual(self.request("GET", "/api/" + path)[0], 404, path)

    def test_accounts_are_off(self):
        self.assertNotIn("account", self.stored())
        self.assertEqual(self.request("POST", "/api/account/register", {"name": "bob", "password": PASSWORD})[0], 403)
        self.assertEqual(self.request("GET", "/api/accounts")[0], 404)
        stale = {**HEADER, "X-Apnea-Deck-Account": "1"}
        self.assertEqual(self.request("PUT", "/api/seances/a", {"id": "a"}, stale)[0], 409)


class AccountsTest(ServerCase):
    settings = {"APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}

    def post(self, action, body, cookie=None):
        """Returns the status, the answer and the cookie."""
        headers = {**HEADER, **({"Cookie": cookie} if cookie else {})}
        request = urllib.request.Request(
            f"{self.url}/api/account/{action}", json.dumps(body).encode(), headers, method="POST")
        try:
            with self.open(request) as r:
                return r.status, json.load(r), (r.headers["Set-Cookie"] or "").split(";")[0]
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error), None

    def admin_code(self, name="david"):
        done = subprocess.run([sys.executable, "-B", str(SERVER), "admin", name], env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.split("#code=")[1].strip()

    def admin(self):
        return self.post("reset", {"code": self.admin_code(), "password": PASSWORD})[2]

    def get(self, cookie, path="/api"):
        status, body = self.request("GET", path, headers={"Cookie": cookie})
        return json.loads(body) if status == 200 else status

    def put(self, cookie, item, owner=None, method="PUT", kind="seances"):
        owner = owner or self.get(cookie)["account"]["id"]
        headers = {**HEADER, "Cookie": cookie, "X-Apnea-Deck-Account": str(owner)}
        return self.request(method, f"/api/{kind}/" + item["id"], item, headers)[0]

    def test_accounts_are_separate(self):
        self.assertEqual(self.post("register", {"name": "bob", "password": PASSWORD})[0], 503)
        david = self.admin()
        status, _, bob = self.post("register", {"name": " Bob ", "password": PASSWORD})
        self.assertEqual(status, 200)
        self.assertEqual(self.post("register", {"name": "bob", "password": PASSWORD})[0], 409)
        for body in ({"name": "a b", "password": PASSWORD}, {"name": "carol", "password": "short"}, {"name": "carol"}, []):
            self.assertEqual(self.post("register", body)[0], 400, body)
        self.assertEqual(self.put(david, {"id": "a", "titre": "David"}), 200)
        self.assertEqual(self.put(bob, {"id": "a", "titre": "Bob"}), 200)
        self.assertEqual(self.put(bob, {"id": "a"}, method="DELETE"), 200)
        self.assertEqual(self.get(david)["seances"], [{"id": "a", "titre": "David"}])
        self.assertEqual(self.get(bob)["seances"], [])
        # Data of another account, or of nobody, is refused
        self.assertEqual(self.put(bob, {"id": "b"}, owner=self.get(david)["account"]["id"]), 409)
        self.assertEqual(self.request("PUT", "/api/seances/b", {"id": "b"}, {**HEADER, "Cookie": bob})[0], 409)
        self.assertEqual(self.request("PUT", "/api/seances/b", {"id": "b"})[0], 401)
        self.assertEqual(self.request("GET", "/api")[0], 401)

    def test_earlier_versions_are_separate(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        for title in ("one", "two"):
            self.put(bob, {"id": "a", "titre": title, "public": True})
        self.put(bob, {"id": "gone", "titre": "gone"})
        self.put(bob, {"id": "gone"}, method="DELETE")
        self.assertEqual(self.get(bob, "/api/versions/seances/a")["items"][0]["item"]["titre"], "one")
        self.assertEqual(self.get(bob, "/api/deleted")["items"][0]["item"]["titre"], "gone")
        for path in ("/api/versions/seances/a", "/api/deleted"):
            self.assertEqual(self.get(bob, path)["account"], self.get(bob)["account"]["id"])
            self.assertEqual(self.get(david, path)["items"], [], "Not even the administrator")
            self.assertEqual(self.request("GET", path)[0], 401)

    def test_public_sessions(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        shared = {"id": "a", "titre": "Shared", "public": True}
        self.put(david, shared)
        self.put(david, {"id": "b", "titre": "Private"})
        self.put(david, {"id": "c", "public": "yes"})
        owner = {**HEADER, "Cookie": david, "X-Apnea-Deck-Account": str(self.get(david)["account"]["id"])}
        self.assertEqual(self.request("PUT", "/api/bilans/d", {"id": "d", "public": True}, owner)[0], 200)
        expected = [{"by": "david", "session": shared}]
        self.assertEqual(self.get("", "/api/public"), expected, "Visible without an account, debriefs never")
        self.assertEqual(self.get(bob, "/api/public"), expected)
        dated = {**shared, "date": "2030-01-08", "faite": "2030-01-08", "nageurs": 8, "couloirs": 2, "t25": 30, "prep": 3}
        self.put(david, dated)
        self.assertEqual(self.get("", "/api/public"), expected, "Dates and group settings are not shown to other people")
        self.assertIn(dated, self.get(david)["seances"], "The creator keeps them")
        self.assertEqual(self.get(david, "/api/public"), [], "The creator already has it")
        # Bob can only write in his own account
        self.assertEqual(self.put(bob, {"id": "a", "titre": "Changed"}), 200)
        self.assertEqual(self.put(bob, {"id": "a"}, method="DELETE"), 200)
        self.assertEqual(self.get(bob, "/api/public"), expected)
        self.put(david, {"id": "a", "titre": "Shared"})
        self.assertEqual(self.get("", "/api/public"), [], "Private again")
        self.put(david, shared)
        self.put(david, {"id": "a"}, method="DELETE")
        self.assertEqual(self.get("", "/api/public"), [])
        self.restart()
        self.assertEqual(self.request("GET", "/api/public")[0], 404)

    def test_link_to_a_public_session(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        shared, path = {"id": "a", "titre": "Shared", "public": True}, "/api/public/bob/a"
        self.put(bob, {**shared, "date": "2030-01-08", "nageurs": 8, "repris": ["x/y"]})
        for cookie in ("", bob, david):
            self.assertEqual(self.get(cookie, path), {"by": "bob", "session": shared})
        missing = self.request("GET", "/api/public/bob/none")
        self.assertEqual(missing[0], 404)
        order = {"name": "bob", "id": "a", "hidden": True}
        self.post("hide", order, david)
        self.assertEqual(self.request("GET", path), missing, "Hidden")
        self.post("hide", {**order, "hidden": False}, david)
        self.assertEqual(self.get("", path)["by"], "bob")
        self.put(bob, {"id": "a", "titre": "Private"})
        self.assertEqual(self.request("GET", path), missing, "Private")
        self.put(bob, shared)
        self.put(bob, {"id": "a"}, method="DELETE")
        self.assertEqual(self.request("GET", path), missing, "Deleted")
        self.put(bob, shared)
        self.assertEqual(self.get("", path)["by"], "bob")
        self.assertEqual(self.post("deactivate", {"name": "bob"}, david)[0], 200)
        self.assertEqual(self.request("GET", path), missing, "Deactivated account")
        self.restart()
        self.assertEqual(self.request("GET", path)[0], 404)

    def test_administrator_hides_a_public_session(self):
        david = self.admin()
        bob, eve = (self.post("register", {"name": n, "password": PASSWORD})[2] for n in ("bob", "eve"))
        shared = {"id": "a", "titre": "Bob", "public": True}
        self.put(bob, shared)
        order = {"name": "bob", "id": "a", "hidden": True}
        for cookie, status in ((None, 401), (eve, 403), (bob, 403), (david, 200)):
            self.assertEqual(self.post("hide", order, cookie)[0], status)
        self.assertEqual(self.post("hide", {**order, "id": "b"}, david)[0], 404)
        self.assertEqual(self.post("hide", {**order, "hidden": "no"}, david)[0], 400)
        self.assertEqual((self.get("", "/api/public"), self.get(eve, "/api/public")), ([], []))
        self.assertEqual(self.get(david, "/api/public"), [{"by": "bob", "session": shared, "hidden": True}])
        self.assertEqual((self.get(bob)["seances"], self.get(bob)["hidden"]), ([shared], ["a"]))
        # Editing, or publishing again, does not undo it
        self.put(bob, {"id": "a", "titre": "Private"})
        self.put(bob, {**shared, "titre": "Again"})
        self.assertEqual(self.get("", "/api/public"), [])
        self.assertEqual(self.post("hide", {**order, "hidden": False}, david)[0], 200)
        self.assertEqual(self.get("", "/api/public")[0]["session"]["titre"], "Again")
        self.assertEqual(self.get(bob)["hidden"], [])

    def test_templates(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        read = lambda cookie: self.get(cookie, "/api/templates")

        add = lambda cookie, kind, item, **more: self.post("shared", {"action": "add", "kind": kind, "id": item["id"], "item": item, **more}, cookie)[0]
        self.assertEqual(add(david, "modeles", {"id": "m", "titre": "Template", "enc": "Someone"}), 200)
        self.assertEqual(add(david, "biblio", {"id": "e", "nom": "Exercise"}), 200)
        self.assertEqual(add(david, "bilans", {"id": "b"}), 400)
        self.assertEqual(add(bob, "modeles", {"id": "x"}), 403)
        # A page from before this request cannot share a template by storing it: it stays private
        self.assertEqual(self.request("PUT", "/api/modeles/x", {"id": "x", "commun": True}, {
            **HEADER, "Cookie": david, "X-Apnea-Deck-Account": "1"})[0], 200)
        # Without an account too. Not the instructor's name, nor what only managers need
        for cookie in ("", bob):
            found = read(cookie)
            self.assertNotIn("gone", found)
            self.assertEqual({i["kind"]: i for i in found["items"]}, {
                "modeles": {"kind": "modeles", "item": {"id": "m", "titre": "Template"}}, "biblio": {"kind": "biblio", "item": {"id": "e", "nom": "Exercise"}}})
        self.assertEqual(len(read(david)["items"]), 2)
        self.assertEqual(self.get("", "/api/public"), [], "Templates are not public sessions")

        self.assertEqual(self.post("template", {"id": "type-3", "hidden": True}, bob)[0], 403)
        self.assertEqual(self.post("template", {"id": "type-3", "hidden": True})[0], 401)
        self.assertEqual(self.post("template", {"id": "other", "hidden": True}, david)[0], 400)
        for _ in range(2):
            self.assertEqual(self.post("template", {"id": "type-3", "hidden": True}, david)[0], 200)
        self.assertEqual(read("")["hidden"], ["type-3"])
        self.assertEqual(self.post("template", {"id": "type-3", "hidden": False}, david)[0], 200)
        self.assertEqual(read("")["hidden"], [])

    def test_provided_exercises(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        read = lambda cookie="": self.get(cookie, "/api/templates")["exercises"]
        change = lambda body, cookie=david: self.post("exercise", body, cookie)[0]
        words = lambda name: {"nom": name, "lignes": ["Easy", "! Watch"]}
        base = {"cat": "Statique", "min": 5, "pour": "deux", "ch": None, "fr": words("Ancien"), "en": words("Old")}
        new = {**base, "min": 8, "mep": 0, "ch": {"t": "libre", "sig": 15}, "fr": words("Nouveau"), "en": words("New")}
        order = {"id": "type-3", "exercise": new, "base": base}

        self.assertEqual(read(), [])
        for cookie, status in ((bob, 403), (None, 401)):
            self.assertEqual(change(order, cookie), status)
            self.assertEqual(change({"id": "type-3", "deleted": True}, cookie), status)
        for wrong in (
            {"id": "type-3"}, {**order, "deleted": True}, {**order, "id": "type-0"}, {**order, "id": "modele-1"}, {**order, "base": None},
            {"id": "type-3", "deleted": "yes"}, {"id": "type-1", "deleted": True},
            *({**order, "exercise": {**new, **part}} for part in (
                {"min": 0}, {"min": True}, {"mep": 31}, {"mep": None}, {"pour": "x"}, {"ch": []}, {"cat": ""}, {"en": None}, {"fr": words(""), "en": words(" ")}, {"en": words("x" * 201)},
                {"en": {"nom": "No lines"}}, {"fr": {"nom": "A", "lignes": [1]}}, {"fr": {"nom": "A", "lignes": ["x" * 1001]}},
                {"fr": {"nom": "A", "lignes": ["x" * 1000] * 50}})),
        ):
            self.assertEqual(change(wrong), 400, wrong)
        self.assertEqual(read(david), [])

        self.assertEqual(change({**order, "exercise": {**new, "other": "ignored"}}), 200)
        self.assertEqual((read(), read(bob)), ([{"id": "type-3", **new}],) * 2)
        self.assertEqual(read(david), [{"id": "type-3", **new, "base": base}])
        # Deleted: its content only remains for the administrator, and comes back with it
        self.assertEqual(change({"id": "type-3", "deleted": True}), 200)
        self.assertEqual(read(bob), [{"id": "type-3", "deleted": True}])
        self.assertEqual(read(david), [{"id": "type-3", **new, "base": base, "deleted": True}])
        self.restart(APNEA_DECK_ACCOUNTS="1")
        self.assertEqual(change({"id": "type-3", "deleted": False}), 200)
        self.assertEqual(read(), [{"id": "type-3", **new}])
        self.assertEqual(change({"id": "type-3", "exercise": None}), 200)
        self.assertEqual(read(david), [])
        self.assertEqual(change({"id": "type-1", **{k: order[k] for k in ("exercise", "base")}}), 200, "The introduction can be changed")

    def test_provided_exercise_in_one_language(self):
        david = self.admin()
        words = lambda name, *lines: {"nom": name, "lignes": list(lines)}
        base = {"cat": "Statique", "min": 5, "pour": "deux", "ch": None, "fr": words("Ancien", "! Seul"), "en": words("Old")}
        new = {**base, "en": words("")}
        self.assertEqual(self.post("exercise", {"id": "type-3", "exercise": new, "base": base}, david)[0], 200)
        self.assertEqual(self.get("", "/api/templates")["exercises"], [{"id": "type-3", **new}])

    def test_provided_sessions(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        read = lambda cookie="": self.get(cookie, "/api/templates")["sessions"]
        change = lambda body, cookie=david: self.post("sessiontemplate", body, cookie)[0]
        exercise = {"cat": "Statique", "min": 5, "pour": "deux", "ch": None, "fr": {"nom": "Calme", "lignes": ["! Surveiller"]}, "en": {"nom": "", "lignes": []}}
        base = {"disc": "statique", "debut": "21:00", "fin": "22:30", "fr": {"titre": "Ancien", "note": ""}, "en": {"titre": "Old", "note": ""}, "ex": [exercise]}
        new = {**base, "niv": ["A1"], "fr": {"titre": "Nouveau", "note": "Doux"}, "en": {"titre": "", "note": ""}, "ex": [exercise, exercise]}
        order = {"id": "modele-1", "session": new, "base": base}

        self.assertEqual(read(), [])
        for cookie, status in ((bob, 403), (None, 401)):
            self.assertEqual(change(order, cookie), status)
            self.assertEqual(change({"id": "modele-1", "deleted": True}, cookie), status)
        for wrong in (
            {"id": "modele-1"}, {**order, "deleted": True}, {**order, "id": "type-1"}, {**order, "base": None}, {"id": "modele-1", "deleted": 1},
            *({**order, "session": {**new, **part}} for part in (
                {"disc": "x"}, {"debut": "25:00"}, {"fin": None}, {"niv": "A1"}, {"niv": ["<b>"]}, {"fr": None}, {"fr": {"titre": " ", "note": ""}},
                {"fr": {"titre": "A", "note": "x" * 1001}}, {"ex": []}, {"ex": [exercise] * 101}, {"ex": [{**exercise, "min": 0}]}, {"ex": None})),
        ):
            self.assertEqual(change(wrong), 400, wrong)
        self.assertEqual(read(david), [])

        self.assertEqual(change({**order, "session": {**new, "other": "ignored"}}), 200)
        self.assertEqual((read(), read(bob)), ([{"id": "modele-1", **new}],) * 2)
        self.assertEqual(read(david), [{"id": "modele-1", **new, "base": base}])
        self.assertEqual(change({"id": "modele-1", "deleted": True}), 200)
        self.assertEqual(read(bob), [{"id": "modele-1", "deleted": True}])
        self.restart(APNEA_DECK_ACCOUNTS="1")
        self.assertEqual(change({"id": "modele-1", "deleted": False}), 200)
        self.assertEqual(read(), [{"id": "modele-1", **new}])
        self.assertEqual(change({"id": "modele-1", "session": None}), 200)
        self.assertEqual(read(david), [])

    def test_sheet_texts(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        sheet = lambda cookie="": self.get(cookie, "/api/templates")["sheet"]
        change = lambda fr, en, cookie=david: self.post("sheet", {"fr": fr, "en": en}, cookie)[0]
        texts = {"avant": ["Calme", "Pas d'hyperventilation"], "aCote": [], "notes": ["Ligne 1"]}

        self.assertEqual(sheet(), {})
        self.assertEqual(change(texts, {}, bob), 403)
        self.assertEqual(change(texts, {}, None), 401)
        for wrong in (None, [], {"avant": "text"}, {"avant": []}, {"probleme": [" "]}, {"notes": [1]}, {"notes": ["x" * 1001]}):
            self.assertEqual(change(texts, wrong), 400, wrong)
        self.assertEqual(sheet(), {}, "Both languages or nothing")
        self.assertEqual(change({**texts, "other": ["ignored"]}, {"pendant": ["Slowly"]}), 200)
        # Everyone reads them, without an account too
        for cookie in ("", bob, david):
            self.assertEqual(sheet(cookie), {"fr": texts, "en": {"pendant": ["Slowly"]}})
        self.assertEqual(change({}, {}), 200)
        self.assertEqual(sheet(), {"fr": {}, "en": {}})

    def test_goals_text(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        read = lambda cookie="": self.get(cookie, "/api/templates")["goalsText"]
        change = lambda fr, en, cookie=david: self.post("goalstext", {"fr": fr, "en": en}, cookie)[0]

        self.assertEqual(read(), {})
        self.assertEqual(change("Texte", None, bob), 403)
        self.assertEqual(change("Texte", None, None), 401)
        for wrong in (1, [], False, "x" * 201):
            self.assertEqual(change("Texte", wrong), 400, wrong)
        self.assertEqual(self.post("goalstext", {"fr": "Texte"}, david)[0], 400)
        self.assertEqual(read(), {}, "Both languages or nothing")
        self.assertEqual(change("Texte", ""), 200)
        # Everyone reads them, without an account too. An empty text is not a missing one.
        for cookie in ("", bob, david):
            self.assertEqual(read(cookie), {"fr": "Texte", "en": ""})
        # Saving the safety page does not erase them
        self.assertEqual(self.post("sheet", {"fr": {}, "en": {}}, david)[0], 200)
        self.assertEqual(read(), {"fr": "Texte", "en": ""})
        self.assertEqual(change(None, "Text"), 200)
        self.assertEqual(read(), {"en": "Text"})

    def test_levels(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        levels = lambda cookie="": self.get(cookie, "/api/templates")["levels"]
        change = lambda code, level, cookie=david: self.post("level", {"code": code, "level": level}, cookie)[0]
        goals = {"nom": "Level", "dist": 60, "n": 4, "m": 25, "inter": 75, "stat": 60, "puis": 25, "puisT": 30, "prof": 10, "autres": "Rescue"}

        self.assertEqual(levels(), [])
        self.assertEqual(change("AP", goals, bob), 403)
        self.assertEqual(change("AP", goals, None), 401)
        for code, level in (
            ("ap", goals), ("A", goals), ("AP", []), ("AP", {}), ("AP", {"nom": "No goal"}), ("AP", {"dist": 0}),
            ("AP", {"dist": 1001}), ("AP", {"dist": True}), ("AP", {"dist": "50"}), ("AP", {"n": 4, "m": 25}),
            ("AP", {"puis": 25}), ("AP", {"stat": 60, "puisT": 30}), ("AP", {"dist": 50, "autres": "x" * 201}),
        ):
            self.assertEqual(change(code, level), 400, (code, level))
        self.assertEqual(levels(), [])

        self.assertEqual(change("AP", {**goals, "other": "ignored"}), 200)
        self.assertEqual(change("NEW2", {"dist": 30, "masque": True}), 200)
        # Everyone reads them, without an account too
        for cookie in ("", bob, david):
            self.assertEqual(levels(cookie), [{"code": "AP", **goals}, {"code": "NEW2", "dist": 30, "masque": True}])
        self.assertEqual(change("NEW2", {"dist": 40}), 200)
        self.assertEqual(change("AP", None), 200)
        self.assertEqual(levels(), [{"code": "NEW2", "dist": 40}])
        for i in range(29):
            self.assertEqual(change(f"L{i}", {"dist": 25}), 200)
        self.assertEqual(change("MORE", {"dist": 25}), 507)
        self.assertEqual(change("NEW2", {"dist": 45}), 200, "A full list can still be changed")

    def test_passwords(self):
        david = self.admin()
        phone = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        self.assertEqual(self.post("password", {"current": "wrong", "password": "another password"}, phone)[0], 403)
        status, _, fresh = self.post("password", {"current": PASSWORD, "password": "another password"}, phone)
        self.assertEqual((status, self.get(phone)), (200, 401), "Other devices are signed out")
        self.assertEqual(self.get(fresh)["account"]["name"], "bob")
        code = self.post("link", {"name": "bob"}, david)[1]["code"]
        self.assertEqual(self.post("reset", {"code": code, "password": PASSWORD})[0], 200)
        self.assertEqual(self.post("reset", {"code": code, "password": PASSWORD})[0], 403, "A link works once")
        status, _, bob = self.post("login", {"name": "BOB", "password": PASSWORD})
        self.assertEqual(status, 200)
        self.assertEqual(self.post("logout", {}, bob)[0], 200)
        self.assertEqual(self.get(bob), 401)
        statuses = [self.post("login", {"name": "bob", "password": "wrong"})[0] for _ in range(6)]
        self.assertEqual(statuses, [403] * 5 + [429])
        stored = b"".join(f.read_bytes() for f in Path(self.folder.name).iterdir())
        self.assertNotIn(PASSWORD.encode(), stored)
        self.assertNotIn(code.encode(), stored)

    def test_only_the_administrator_manages(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        for action in ("create", "link", "activate", "refuse", "deactivate", "reactivate", "promote", "demote", "appoint", "dismiss", "write"):
            self.assertEqual(self.post(action, {"name": "bob"}, bob)[0], 403, action)
            self.assertEqual(self.post(action, {"name": "bob"})[0], 401, action)
        self.assertEqual(self.get(bob, "/api/accounts"), 403)
        self.assertEqual(len(self.get(david, "/api/accounts")), 2)
        self.assertEqual(self.post("refuse", {"name": "bob"}, david)[0], 404, "An active account is never deleted")
        self.assertEqual(self.post("link", {"name": "david"}, david)[0], 404)
        done = subprocess.run([sys.executable, "-B", str(SERVER), "admin", "bob"], env=self.env, capture_output=True)
        self.assertNotEqual(done.returncode, 0, "An ordinary account does not become administrator")

    def test_names_of_the_person(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        self.assertEqual(self.get(bob, "/api/names"), {"first": "", "last": ""})
        self.assertEqual(self.get("", "/api/names"), 401)
        self.assertEqual(self.post("names", {"first": " Zoé  Ann ", "last": "Exemple"}, bob)[0], 200)
        self.assertEqual(self.get(bob, "/api/names"), {"first": "Zoé Ann", "last": "Exemple"})
        for bad in ({"first": "a" * 41}, {"first": "a\nb"}, {"first": None}, {"first": "\ud800"}):
            self.assertEqual(self.post("names", {"first": "", "last": "", **bad}, bob)[0], 400, bad)
        self.assertEqual(self.post("names", {"first": "x", "last": "y"})[0], 401)
        found = self.get(david, "/api/accounts")[0]
        self.assertEqual((found["name"], found["first"], found["last"], found["created"][:2]), ("bob", "Zoé Ann", "Exemple", "20"))
        # Never where other people look, nor in what the phone keeps
        self.put(bob, {"id": "a", "public": True})
        for cookie, path in (("", "/api/public"), (david, "/api/public"), (bob, "/api"), ("", "/api/templates")):
            self.assertNotIn("Exemple", json.dumps(self.get(cookie, path)))
        self.assertEqual(self.post("names", {"first": "", "last": ""}, bob)[0], 200)
        self.assertEqual(self.get(david, "/api/accounts")[0]["last"], "")

    def test_several_administrators(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        link = self.post("link", {"name": "bob"}, david)[1]["code"]
        order = {"name": "bob", "current": PASSWORD}
        self.assertEqual(self.post("promote", {**order, "current": "wrong"}, david)[0], 403)
        self.assertEqual(self.post("promote", order, bob)[0], 403)
        self.post("create", {"name": "new"}, david)
        self.assertEqual(self.post("promote", {**order, "name": "new"}, david)[0], 409, "Could never sign in")
        self.assertEqual(self.post("promote", order, david)[0], 200)
        self.assertEqual(self.post("promote", order, david)[0], 404)
        self.assertTrue(self.get(bob)["account"]["admin"], "Without signing in again")
        self.assertEqual(self.post("reset", {"code": link, "password": PASSWORD})[0], 403)
        self.assertEqual(self.post("link", {"name": "bob"}, david)[0], 404)
        for action in ("demote", "deactivate"):
            self.assertEqual(self.post(action, {"name": "bob"}, bob)[0], 404, "Not oneself")

        # What they shared stays shared, without their rights and without their account
        self.assertEqual(self.post("shared", {"action": "add", "kind": "modeles", "id": "m", "item": {"id": "m", "titre": "One"}}, bob)[0], 200)
        offered = lambda: [i["item"]["titre"] for i in self.get("", "/api/templates")["items"]]
        self.assertEqual(self.post("demote", {"name": "bob"}, david)[0], 200)
        self.assertEqual(self.get(bob, "/api/accounts"), 403)
        self.assertEqual(offered(), ["One"])
        self.post("promote", order, david)
        self.assertEqual(self.post("deactivate", {"name": "bob"}, david)[0], 200)
        self.assertEqual((offered(), self.get(bob)), (["One"], 401))
        self.assertEqual(self.post("reactivate", {"name": "bob"}, david)[0], 200)

        # Both at the same time: one of them remains
        bob = self.post("login", {"name": "bob", "password": PASSWORD})[2]
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(self.post, "deactivate", {"name": n}, c) for n, c in (("bob", david), ("david", bob))]
        self.assertEqual(sorted(job.result()[0] == 200 for job in jobs), [False, True])

        # The command on the server has the last word
        code = self.admin_code()
        david = self.post("reset", {"code": code, "password": PASSWORD})[2]
        self.assertTrue(self.get(david)["account"]["admin"])

    def test_content_manager(self):
        david = self.admin()
        bob, eve = (self.post("register", {"name": n, "password": PASSWORD})[2] for n in ("bob", "eve"))
        self.assertEqual(self.post("appoint", {"name": "bob"}, david)[0], 200, "Without a password")
        for name in ("bob", "david", "nobody"):
            self.assertEqual(self.post("appoint", {"name": name}, david)[0], 404, name)
        me = self.get(bob)["account"]
        self.assertEqual((me["admin"], me["manager"]), (False, True), "Without signing in again")
        self.assertEqual({a["name"]: a["manager"] for a in self.get(david, "/api/accounts")}, {"bob": True, "david": False, "eve": False})

        # Everything about the content, and nothing about the accounts
        words = lambda name: {"nom": name, "lignes": ["! Watch"]}
        exercise = {"cat": "Statique", "min": 5, "pour": "deux", "ch": None, "fr": words("Un"), "en": words("One")}
        session = {"disc": "statique", "debut": "21:00", "fin": "22:30", "niv": [], "fr": {"titre": "Un", "note": ""}, "en": {"titre": "One", "note": ""}, "ex": [exercise]}
        self.put(eve, {"id": "a", "titre": "Eve", "public": True})
        content = (
            ("template", {"id": "type-3", "hidden": True}), ("exercise", {"id": "type-4", "exercise": exercise, "base": exercise}),
            ("sessiontemplate", {"id": "modele-1", "session": session, "base": session}), ("level", {"code": "AP", "level": {"dist": 50}}),
            ("sheet", {"fr": {}, "en": {}}), ("goalstext", {"fr": "Doucement", "en": "Slowly"}), ("hide", {"name": "eve", "id": "a", "hidden": True}),
            ("shared", {"action": "add", "kind": "biblio", "id": "e", "item": {"id": "e", "nom": "Added"}}),
        )
        for action, body in content:
            self.assertEqual(self.post(action, body)[0], 401, action)
            self.assertEqual(self.post(action, body, eve)[0], 403, action)
            self.assertEqual(self.post(action, body, bob)[0], 200, action)
        self.assertEqual(self.get(bob, "/api/public"), [{"by": "eve", "session": {"id": "a", "titre": "Eve", "public": True}, "hidden": True}])
        self.assertEqual(self.get(bob, "/api/shared/biblio/e"), {"items": [], "account": me["id"]})
        for cookie in (eve, ""):
            self.assertEqual(self.get(cookie, "/api/shared/biblio/e"), 403)
        for action in ("create", "link", "activate", "refuse", "deactivate", "reactivate", "promote", "demote", "appoint", "dismiss", "write", "testmail"):
            self.assertEqual(self.post(action, {"name": "eve", "current": PASSWORD}, bob)[0], 403, action)
        self.assertEqual(self.get(bob, "/api/accounts"), 403)

        # A forgotten password does not change the role, and neither does a deactivation
        code = self.post("link", {"name": "bob"}, david)[1]["code"]
        bob = self.post("reset", {"code": code, "password": PASSWORD})[2]
        self.assertTrue(self.get(bob)["account"]["manager"])
        self.assertEqual(self.post("deactivate", {"name": "bob"}, david)[0], 200)
        self.assertEqual(self.post("level", {"code": "AP", "level": None}, bob)[0], 401)
        self.assertEqual(self.post("reactivate", {"name": "bob"}, david)[0], 200)
        bob = self.post("login", {"name": "bob", "password": PASSWORD})[2]
        self.assertEqual(self.post("level", {"code": "AP", "level": None}, bob)[0], 200)
        # An administrator is no longer a content manager, and becomes an ordinary account afterwards
        self.assertEqual(self.post("promote", {"name": "bob", "current": PASSWORD}, david)[0], 200)
        self.assertEqual(self.post("dismiss", {"name": "bob"}, david)[0], 404)
        self.assertEqual(self.post("demote", {"name": "bob"}, david)[0], 200)
        self.assertEqual(self.post("level", {"code": "AP", "level": None}, bob)[0], 403)
        self.post("appoint", {"name": "bob"}, david)
        self.assertEqual(self.post("dismiss", {"name": "bob"}, david)[0], 200)
        for action, body in content:
            self.assertEqual(self.post(action, body, bob)[0], 403, action)
        self.assertEqual([i["item"]["nom"] for i in self.get("", "/api/templates")["items"]], ["Added"], "It stays without its author")

    def test_shared_content_of_several_people(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        self.post("appoint", {"name": "bob"}, david)
        owner = self.get(bob)["account"]["id"]
        change = lambda cookie, action, item_id="e", kind="biblio", **more: self.post("shared", {"action": action, "kind": kind, "id": item_id, **more}, cookie)
        items = lambda cookie=david: {i["item"]["id"]: i for i in self.get(cookie, "/api/templates")["items"]}
        gone = lambda: [i["item"]["nom"] for i in self.get(david, "/api/templates")["gone"]]
        mine = lambda: self.get(bob)["biblio"]
        item = {"id": "e", "nom": "One"}

        # It leaves the account of its author, also on their other phones, and is not one of their deleted exercises
        self.request("PUT", "/api/biblio/e", {**item, "enc": "Someone"}, {**HEADER, "Cookie": bob, "X-Apnea-Deck-Account": str(owner)})
        self.assertEqual(change(bob, "add", item={**item, "enc": "Someone", "commun": True}, move=True)[:2], (200, {"ok": True, "id": "e"}))
        self.assertEqual((mine(), self.get(bob)["supprimes"]), ([], ["biblio/e"]))
        self.assertEqual(self.get(bob, "/api/deleted")["items"], [])
        self.assertEqual(items()["e"]["item"], item)

        # Two people at once: the second one is told, and nothing is overwritten
        v = items()["e"]["v"]
        self.assertEqual(change(david, "change", v=v, item={"id": "e", "nom": "Two"})[0], 200)
        for action in ("change", "delete", "take"):
            self.assertEqual(change(bob, action, v=v, item={"id": "e", "nom": "Three"})[0], 409, action)
            self.assertEqual(change(bob, action, item=item)[0], 409, action)
        self.assertEqual(items()["e"]["item"]["nom"], "Two")
        self.assertEqual([i["item"] for i in self.get(bob, "/api/shared/biblio/e")["items"]], [item])

        # Hidden: only who manages the content still receives it
        self.assertEqual(self.post("template", {"id": "e", "hidden": True}, bob)[0], 200)
        self.assertEqual((items(""), list(items())), ({}, ["e"]))
        self.assertEqual(self.post("template", {"id": "e", "hidden": False}, david)[0], 200)
        self.assertEqual(list(items("")), ["e"])

        # Deleted, then restored by someone else
        self.assertEqual(change(bob, "restore")[0], 404, "Not deleted")
        self.assertEqual(change(bob, "delete", v=items()["e"]["v"])[0], 200)
        self.assertEqual((items(), gone()), ({}, ["Two"]))
        self.assertEqual(change(david, "restore")[0], 200)
        self.assertEqual((items()["e"]["item"]["nom"], gone()), ("Two", []))

        # An id already in use, or that of a provided one, gets another one
        for taken in ("e", "type-3", "modele-1"):
            status, answer, _ = change(david, "add", taken, item={"id": taken, "nom": "Other"})
            self.assertEqual(status, 200)
            self.assertNotEqual(answer["id"], taken)
        self.assertEqual(len(items()), 4)

        # Taken back: private again, for the person who does it
        self.assertEqual(change(bob, "take", v=items()["e"]["v"])[1], {"ok": True, "id": "e"})
        self.assertEqual((mine(), gone()), ([{"id": "e", "nom": "Two"}], []))
        self.assertNotIn("e", items())
        self.assertEqual(change(david, "restore")[0], 404, "It was not deleted")

        for wrong in (
            {"action": "other"}, {"kind": "seances"}, {"id": "E!"}, {"id": None}, {"action": "add"}, {"action": "add", "item": {"id": "z"}}, {"action": "add", "item": []},
        ):
            self.assertEqual(self.post("shared", {"action": "delete", "kind": "biblio", "id": "e", **wrong}, david)[0], 400, wrong)
        before = items()
        status = 200
        for i in range(9):
            if status == 200:
                status = change(david, "add", f"big{i}", item={"id": f"big{i}", "nom": "x" * 150_000})[0]
        self.assertEqual((status, len(items()) - len(before)), (507, 3), "Nobody would receive what does not fit")

    def test_cycle_templates(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        owner = self.get(david)["account"]["id"]
        change = lambda cookie, action, item_id="c", **more: self.post("shared", {"action": action, "kind": "cyclesmodeles", "id": item_id, **more}, cookie)
        items = lambda cookie="": [i["item"] for i in self.get(cookie, "/api/templates")["items"]]
        session = {"id": "s", "titre": "One", "ex": [{"id": "e", "nom": "Step"}]}
        item = {"id": "c", "titre": "Cycle", "but": "", "seances": [session]}
        private = {"date": "2030-01-01", "faite": "2030-01-01", "enc": "Someone", "nageurs": 8, "repris": ["x/y"], "public": True, "issu": "m/modeles/x"}
        sent = {**item, "seances": [{**session, **private, "ex": [{**session["ex"][0], "issu": "c/biblio/type-3"}]}]}
        headers = {**HEADER, "Cookie": david, "X-Apnea-Deck-Account": str(owner)}

        # Private to its account. The exercises chosen for it count, the template does not
        self.assertEqual(self.request("PUT", "/api/cyclesmodeles/c", sent, headers)[0], 200)
        self.assertEqual((self.get(david)["cyclesmodeles"], self.get(bob)["cyclesmodeles"], items()), ([sent], [], []))
        self.assertEqual(list(self.get(david)["uses"]["mine"]), [])
        self.assertEqual(list(self.get(david, "/api/templates")["uses"]["shared"]), ["biblio/type-3"])

        # Shared: nothing private in its sessions, and only who manages the content can do it
        self.assertEqual(change(bob, "add", item=sent)[0], 403)
        self.assertEqual(change(david, "add", item=sent, move=True)[:2], (200, {"ok": True, "id": "c"}))
        self.assertEqual((items(), self.get(david)["cyclesmodeles"]), ([item], []))
        v = self.get(david, "/api/templates")["items"][0]["v"]
        self.assertEqual(change(david, "change", v=v, item={**sent, "titre": "Two"})[0], 200)
        self.assertEqual(items(), [{**item, "titre": "Two"}])
        self.assertEqual(change(david, "delete", v=v)[0], 409)
        self.assertEqual([i["item"] for i in self.get(david, "/api/shared/cyclesmodeles/c")["items"]], [item])
        self.assertEqual(change(david, "delete", v=self.get(david, "/api/templates")["items"][0]["v"])[0], 200)
        self.assertEqual((items(), change(david, "restore")[0], items()), ([], 200, [{**item, "titre": "Two"}]))

        # Hidden for everyone, the provided ones too
        for template in ("c", "cycle-1"):
            self.assertEqual(self.post("template", {"id": template, "hidden": True}, david)[0], 200)
            self.assertEqual(self.post("template", {"id": template, "hidden": True}, bob)[0], 403)
        self.assertEqual((items(), self.get("", "/api/templates")["hidden"]), ([], ["c", "cycle-1"]))
        self.assertNotEqual(change(david, "add", "cycle-1", item={**item, "id": "cycle-1"})[1]["id"], "cycle-1")


    def test_theme_of_a_provided_exercise(self):
        david = self.admin()
        words = {"nom": "A", "lignes": []}
        base = {"cat": "Technique", "min": 5, "pour": "deux", "ch": None, "fr": words, "en": words}
        for theme, status in (("relaxation", 200), ("", 200), ("other", 400), (None, 400), ([], 400)):
            self.assertEqual(self.post("exercise", {"id": "type-5", "exercise": {**base, "theme": theme}, "base": base}, david)[0], status, theme)
        self.assertEqual(self.get("", "/api/templates")["exercises"], [{"id": "type-5", **base, "theme": ""}])

    def test_use_count(self):
        admin = self.admin()
        for name in ("alice", "bob"):
            self.post("register", {"name": name, "password": PASSWORD})
        alice, bob = (self.post("login", {"name": n, "password": PASSWORD})[2] for n in ("alice", "bob"))
        mine = lambda who: self.get(who)["uses"]["mine"]
        shared = lambda who="": self.get(who, "/api/templates")["uses"]
        month = time.strftime("%Y-%m", time.gmtime())
        today = time.strftime("%Y-%m-%d", time.gmtime())

        # The session arrives before the exercise it was made from: both are new
        steps = [{"id": "s1", "nom": "A", "issu": "m/biblio/e1"}, {"id": "s2", "nom": "B", "issu": "c/biblio/type-3"}, {"id": "s3", "nom": "C"}]
        session = {"id": "one", "titre": "S", "issu": "c/modeles/modele-1", "public": True, "ex": steps}
        self.put(alice, session)
        self.put(alice, {"id": "e1", "nom": "A"}, kind="biblio")
        self.assertEqual(mine(alice), {"biblio/e1": [1, month, today]})
        self.assertEqual(mine(bob), {})
        self.assertEqual(shared(admin)["shared"], {"biblio/type-3": [1, month, None], "modeles/modele-1": [1, month, None]})
        self.assertTrue(shared(admin)["exact"])
        self.assertEqual(shared(admin)["since"], today)
        for reader in (alice, bob, ""):
            self.assertEqual((shared(reader)["shared"], shared(reader)["exact"]), ({}, False), "A small total is not given")

        # The same copies again, changed, deleted and restored: nothing more
        self.put(alice, {**session, "titre": "T"})
        self.put(alice, session, method="DELETE")
        self.put(alice, session)
        self.assertEqual(mine(alice)["biblio/e1"][0], 1)
        # The link stays in the owner's own sessions
        public = self.get(bob, "/api/public"), self.get("", "/api/public/alice/one")
        self.assertNotIn("issu", json.dumps(public))
        self.assertIn("issu", json.dumps(self.get(alice)["seances"]))

        # An account cannot count for another one, nor for something that does not exist
        self.put(bob, {"id": "two", "ex": [
            {"id": "b1", "issu": "m/biblio/e1"}, {"id": "b2", "issu": "c/biblio/e1"}, {"id": "b3", "issu": "c/biblio/modele-1"},
            {"id": "b4", "issu": "c/seances/one"}, {"id": "b5", "issu": 3}, {"id": {}, "issu": "c/biblio/type-3"}, "x"]})
        self.assertEqual(mine(alice)["biblio/e1"][0], 1)
        self.assertEqual(list(shared(admin)["shared"]), ["biblio/type-3", "modeles/modele-1"])

        # From 5 uses, everyone sees the number, but not the month
        for n in range(3):
            self.put(bob, {"id": f"d{n}", "et": [{"id": f"t{n}", "issu": "c/biblio/type-3"}, {"id": f"u{n}"}]}, kind="bilans")
        self.assertEqual(shared()["shared"], {})
        self.put(bob, {"id": "m1", "ex": [{"id": "t9", "issu": "c/biblio/type-3"}]}, kind="modeles")
        self.assertEqual(shared()["shared"], {"biblio/type-3": [5, None, None]})

        # The count follows an exercise that is shared, used there, then taken back
        self.put(admin, {"id": "x1", "nom": "X", "issu": "c/biblio/type-4"}, kind="biblio")
        self.put(admin, {"id": "three", "ex": [{"id": "a1", "issu": "m/biblio/x1"}]})
        item = {"id": "x1", "nom": "X", "issu": "c/biblio/type-4"}
        self.post("shared", {"action": "add", "kind": "biblio", "id": "x1", "item": item, "move": True}, admin)
        # Made on another phone before it was moved
        self.put(admin, {"id": "four", "ex": [{"id": "a2", "issu": "m/biblio/x1"}]})
        self.put(bob, {"id": "five", "ex": [{"id": "b9", "issu": "c/biblio/x1"}]})
        self.assertEqual(shared(admin)["shared"]["biblio/x1"], [3, month, today])
        self.assertEqual(shared(bob)["shared"]["biblio/x1"], [None, None, today])
        self.assertNotIn("biblio/x1", mine(admin))
        entry = next(x for x in self.get(admin, "/api/templates")["items"])
        self.assertNotIn("issu", json.dumps(entry))
        self.post("shared", {"action": "delete", "kind": "biblio", "id": "x1", "v": entry["v"]}, admin)
        self.post("shared", {"action": "restore", "kind": "biblio", "id": "x1"}, admin)
        self.assertEqual(shared(admin)["shared"]["biblio/x1"][0], 3)
        self.post("shared", {"action": "take", "kind": "biblio", "id": "x1", "v": entry["v"]}, admin)
        self.assertEqual(mine(admin)["biblio/x1"], [3, month, today])
        self.assertNotIn("biblio/x1", shared(admin)["shared"])

        # Exercises chosen for a shared template: counted, and the template keeps no link
        template = {"id": "sm", "titre": "M", "ex": [{"id": "z", "nom": "Z", "issu": "c/biblio/type-9"}]}
        self.post("shared", {"action": "add", "kind": "modeles", "id": "sm", "item": template}, admin)
        entry = next(x for x in self.get(admin, "/api/templates")["items"])
        self.assertNotIn("issu", json.dumps(entry))
        self.assertNotIn("biblio/type-9", shared(admin)["shared"])
        change = {"action": "change", "kind": "modeles", "id": "sm", "v": entry["v"], "item": template, "uses": [{"id": "z", "issu": "c/biblio/type-9"}]}
        self.assertEqual(self.post("shared", change, admin)[0], 200)
        self.assertEqual(shared(admin)["shared"]["biblio/type-9"][0], 1)

    def test_use_count_when_accounts_are_turned_on(self):
        self.restart(APNEA_DECK_ACCOUNTS="0")
        self.request("PUT", "/api/biblio/e1", {"id": "e1", "nom": "A"})
        session = {"id": "one", "ex": [{"id": "s1", "issu": "m/biblio/e1"}, {"id": "s2", "issu": "c/biblio/type-3"}]}
        self.request("PUT", "/api/seances/one", session)
        uses = self.stored()["uses"]
        self.assertEqual((uses["mine"]["biblio/e1"][0], uses["shared"]["biblio/type-3"][0]), (1, 1))
        self.restart(**self.settings)
        admin = self.admin()
        self.put(admin, {**session, "titre": "Changed"})
        self.assertEqual(self.get(admin)["uses"]["mine"]["biblio/e1"][0], 1, "Already counted before the accounts")

    def test_move_of_what_administrators_shared(self):
        david = self.admin()
        for name in ("bob", "eve"):
            self.post("register", {"name": name, "password": PASSWORD})
            self.post("promote", {"name": name, "current": PASSWORD}, david)
        self.process.kill()
        self.process.wait()
        # As an earlier version left it: bob is no longer an administrator, eve is deactivated
        path = Path(self.folder.name) / "apnea-deck.db"
        db = sqlite3.connect(path)
        db.execute("ALTER TABLE accounts DROP COLUMN manager")
        db.execute("UPDATE accounts SET admin=0 WHERE name='bob'")
        db.execute("UPDATE accounts SET active=0, disabled=1 WHERE name='eve'")
        ids = dict(db.execute("SELECT name, n FROM accounts"))
        for name, kind, item_id, public in (
            ("david", "biblio", "e", 1), ("david", "modeles", "m", 1), ("david", "biblio", "own", 0), ("david", "seances", "s", 1), ("bob", "biblio", "e", 1), ("eve", "modeles", "m", 1),
        ):
            content = json.dumps({"id": item_id, "nom": name, "enc": "Someone", **({"commun": True} if public else {})})
            db.execute("INSERT INTO items(owner, kind, id, content, updated, public) VALUES(?,?,?,?,'2026',?)", (ids[name], kind, item_id, content, public))
        db.commit()
        db.close()
        self.restart(APNEA_DECK_ACCOUNTS="1")
        shared = self.get("", "/api/templates")
        self.assertEqual(sorted((i["kind"], i["item"]["id"], i["item"]["nom"]) for i in shared["items"]), [("biblio", "e", "david"), ("modeles", "m", "david")])
        self.assertNotIn("Someone", json.dumps(shared["items"]))
        data = self.get(david)
        self.assertEqual(([i["id"] for i in data["biblio"]], data["modeles"], len(data["seances"])), (["own"], [], 1))
        self.assertEqual(sorted(data["supprimes"]), ["biblio/e", "modeles/m"])
        self.assertEqual(self.get(david, "/api/deleted")["items"], [])
        self.assertEqual(len(self.get("", "/api/public")), 1, "A public session stays public")
        bob = self.post("login", {"name": "bob", "password": PASSWORD})[2]
        self.assertEqual([i["nom"] for i in self.get(bob)["biblio"]], ["bob"], "Private, in their account")
        db = sqlite3.connect(path)
        rows = lambda: (db.execute("SELECT * FROM items ORDER BY n").fetchall(), db.execute("SELECT count(*) FROM revisions").fetchone())
        before = rows()
        self.restart(APNEA_DECK_ACCOUNTS="1")
        self.assertEqual(rows(), before, "Only once")
        db.close()

    def test_registration_needs_approval(self):
        self.restart(APNEA_DECK_ACCOUNTS="1")  # The default
        david = self.admin()
        for name in ("bob", "eve"):
            status, _, cookie = self.post("register", {"name": name, "password": PASSWORD})
            self.assertEqual((status, cookie), (202, ""))
        self.assertEqual(self.post("login", {"name": "bob", "password": PASSWORD})[0], 423)
        self.assertEqual(self.post("activate", {"name": "bob"}, david)[0], 200)
        self.assertEqual(self.post("refuse", {"name": "eve"}, david)[0], 200)
        self.assertEqual(self.post("login", {"name": "bob", "password": PASSWORD})[0], 200)
        self.assertEqual(self.post("login", {"name": "eve", "password": PASSWORD})[0], 403)

    def test_registration_closed(self):
        self.restart(APNEA_DECK_ACCOUNTS="1", APNEA_DECK_REGISTRATION="closed")
        david = self.admin()
        self.assertEqual(self.post("register", {"name": "bob", "password": PASSWORD})[0], 403)
        code = self.post("create", {"name": "bob"}, david)[1]["code"]
        bob = self.post("reset", {"code": code, "password": PASSWORD})[2]
        self.assertEqual(self.get(bob)["account"]["name"], "bob")

    def test_database_from_before_accounts(self):
        self.process.kill()
        self.process.wait()
        path = Path(self.folder.name) / "apnea-deck.db"
        for file in Path(self.folder.name).iterdir():
            file.unlink()
        db = sqlite3.connect(path)
        db.executescript("""
CREATE TABLE items(n INTEGER PRIMARY KEY, kind TEXT NOT NULL, id TEXT NOT NULL,
  content TEXT, updated TEXT NOT NULL, UNIQUE(kind, id));
CREATE TABLE revisions(n INTEGER PRIMARY KEY, item INTEGER NOT NULL, content TEXT, updated TEXT NOT NULL);
INSERT INTO items VALUES(7, 'seances', 'a', '{"id":"a","titre":"Old"}', '2026');
INSERT INTO revisions VALUES(1, 7, '{"id":"a","titre":"Older"}', '2025');""")
        db.close()
        old = {"id": "a", "titre": "Old"}
        self.start()
        self.assertEqual(self.stored()["seances"], [old])
        self.restart(APNEA_DECK_ACCOUNTS="1")
        david = self.admin()
        self.assertEqual(self.get(david)["seances"], [old], "The administrator receives what was shared")
        self.restart()
        self.assertEqual(self.stored()["seances"], [], "Private sessions stay hidden without accounts")
        self.assertEqual(self.request("PUT", "/api/seances/a", {"id": "a", "titre": "Shared"})[0], 200)
        self.restart(APNEA_DECK_ACCOUNTS="1")
        self.assertEqual({s["titre"] for s in self.get(david)["seances"]}, {"Old", "Shared"}, "Nothing is lost")
        db = sqlite3.connect(path)
        self.assertEqual(db.execute("SELECT item FROM revisions").fetchall(), [(7,)])
        db.close()


if __name__ == "__main__":
    unittest.main()
