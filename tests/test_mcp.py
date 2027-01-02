"""Tests of the optional connector for Claude. They play the part of Claude: no outside service is called.
Run with: python -m unittest discover tests"""
import base64
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_oidc
import test_server
from fake_oidc import FakeProvider
from test_server import HEADER, PASSWORD, SERVER

URL = "https://apnea.example.org"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
CLIENT = "https://claude.ai/oauth/claude-client"
VERIFIER = "v" * 50
MODERN, META = "2026-07-28", "io.modelcontextprotocol/"
ON = {"APNEA_DECK_CLAUDE": "1", "APNEA_DECK_URL": URL, "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_REGISTRATION": "open"}
ADDRESSES = ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-authorization-server",
             "/oauth/authorize", "/oauth/allow", "/mcp")


def exercise(**more):
    return {"nom": "Apnées courtes", "cat": "Statique", "min": 10, "lignes": ["4 apnées", "! Un surveillant par apnéiste"], **more}


def session(**more):
    return {"titre": "Statique", "disc": "statique", "debut": "21:00", "fin": "22:30", "ex": [exercise()], **more}


class ClaudeCase(test_server.ServerCase):
    settings = ON
    post, admin_code, admin, get, put = (getattr(test_server.AccountsTest, n) for n in ("post", "admin_code", "admin", "get", "put"))

    def setUp(self):
        super().setUp()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), test_oidc.NoRedirect).open
        self.david = self.admin()
        self.bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]

    def raw(self, method, path, body=None, headers=()):
        """Returns the status, the headers and the body."""
        request = urllib.request.Request(self.url + path, body, dict(headers), method=method)
        try:
            with self.opener(request) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read()

    def authorize(self, **changes):
        values = {"client_id": CLIENT, "redirect_uri": CALLBACK, "response_type": "code", "state": "st&te", "code_challenge_method": "S256",
                  "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode(),
                  "resource": URL + "/mcp", "scope": "sessions offline_access", **changes}
        query = urllib.parse.urlencode({k: v for k, v in values.items() if v is not None})
        status, headers, _ = self.raw("GET", "/oauth/authorize?" + query)
        return status, headers["Location"] or ""

    def allow(self, cookie, allow=True, debriefs=False):
        """Returns what Claude receives at its address."""
        request = self.authorize()[1].split("#claude=")[1]
        status, answer, _ = self.post("claude", {"request": request, "allow": allow, "debriefs": debriefs}, cookie)
        self.assertEqual(status, 200)
        self.assertTrue(answer["url"].startswith(CALLBACK + "?"))
        return dict(urllib.parse.parse_qsl(answer["url"].split("?")[1]))

    def token(self, **values):
        status, headers, body = self.raw("POST", "/oauth/token", urllib.parse.urlencode(values).encode())
        self.assertEqual(headers["Cache-Control"], "no-store")
        return status, json.loads(body)

    def exchange(self, code, **changes):
        return self.token(**{"grant_type": "authorization_code", "code": code, "client_id": CLIENT, "redirect_uri": CALLBACK,
                             "code_verifier": VERIFIER, "resource": URL + "/mcp", **changes})

    def refresh(self, token, **changes):
        return self.token(**{"grant_type": "refresh_token", "refresh_token": token, "client_id": CLIENT, **changes})

    def connect(self, cookie, debriefs=False):
        status, tokens = self.exchange(self.allow(cookie, debriefs=debriefs)["code"])
        self.assertEqual(status, 200)
        return tokens

    def ask(self, token, method, parameters=None, headers=(), **more):
        """A message of the newest version. Returns the status and the answer."""
        parameters = {**(parameters or {}), "_meta": {META + "protocolVersion": MODERN, META + "clientInfo": {"name": "test", "version": "1"},
                                                      META + "clientCapabilities": {}}}
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json", "MCP-Protocol-Version": MODERN, "Mcp-Method": method,
                   **({"Mcp-Name": parameters["name"]} if "name" in parameters else {}), **dict(headers)}
        status, _, body = self.raw("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": parameters, **more}).encode(),
                                   {k: v for k, v in headers.items() if v is not None})
        return status, json.loads(body) if body else None

    def tool(self, token, name, **arguments):
        """The result of a tool, or the text of its refusal."""
        status, answer = self.ask(token, "tools/call", {"name": name, "arguments": arguments})
        self.assertEqual(status, 200, answer)
        text = answer["result"]["content"][0]["text"]
        return text if answer["result"]["isError"] else json.loads(text)

    def works(self, token):
        return self.ask(token, "tools/list")[0] == 200

    def database(self, query, *values):
        db = sqlite3.connect(Path(self.folder.name) / "apnea-deck.db")
        with db:
            rows = db.execute(query, values).fetchall()
        db.close()
        return rows


class ConnectionTest(ClaudeCase):
    def test_off(self):
        token = self.connect(self.david)["access_token"]
        proposal = self.tool(token, "propose_session", language="fr", session=session())["id"]
        for change in ({"APNEA_DECK_CLAUDE": ""}, {"APNEA_DECK_URL": "http://localhost:8000"}, {"APNEA_DECK_URL": URL + "/apnea"},
                       {"APNEA_DECK_CLAUDE": "maybe"}, {"APNEA_DECK_ACCOUNTS": ""}):
            self.restart(**{**ON, **change})
            for address in ADDRESSES:
                self.assertEqual(self.raw("GET", address)[0], 404, (change, address))
            for address in ("/mcp", "/oauth/token", "/oauth/register"):
                self.assertEqual(self.raw("POST", address, b"{}")[0], 403, (change, address))
            self.assertEqual(self.database("SELECT count(*) FROM claude_accesses"), [(0,)])
        # What was received is still there, and the access does not come back by itself
        self.restart(**{**ON, "APNEA_DECK_CLAUDE": ""})
        stored = self.get(self.david)
        self.assertEqual((stored["proposals"][0]["id"], stored["account"]["claude"]), (proposal, None))
        self.restart(**ON)
        self.assertFalse(self.works(token))

    def test_the_log_says_why(self):
        for change, reason in (({"APNEA_DECK_ACCOUNTS": ""}, "ACCOUNTS"), ({"APNEA_DECK_URL": ""}, "URL"), ({"APNEA_DECK_CLAUDE": "x"}, "1 or 0")):
            with tempfile.TemporaryDirectory() as folder:
                process = subprocess.Popen([sys.executable, "-B", str(SERVER)], stdout=subprocess.PIPE, text=True,
                                           env={**self.env, **ON, "APNEA_DECK_PORT": "0", "APNEA_DECK_DATA": folder, **change})
                process.stdout.readline()
                line = process.stdout.readline()
                process.kill()
                process.communicate()
                self.assertIn("stays off", line)
                self.assertIn(reason, line)

    def test_metadata(self):
        status, headers, _ = self.raw("POST", "/mcp", b"{}")
        self.assertEqual(status, 401)
        self.assertIn(f'resource_metadata="{URL}/.well-known/oauth-protected-resource/mcp"', headers["WWW-Authenticate"])
        resource = json.loads(self.raw("GET", "/.well-known/oauth-protected-resource/mcp")[2])
        self.assertEqual((resource["resource"], resource["authorization_servers"]), (URL + "/mcp", [URL]))
        server = json.loads(self.raw("GET", "/.well-known/oauth-authorization-server")[2])
        self.assertEqual(server["issuer"], URL)
        # What Claude looks for before using its published identity
        self.assertTrue(server["client_id_metadata_document_supported"])
        self.assertEqual(server["token_endpoint_auth_methods_supported"], ["none"])
        self.assertEqual(server["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(self.raw("GET", "/mcp")[0], 405)

    def test_registration(self):
        def register(addresses):
            return self.raw("POST", "/oauth/register", json.dumps({"redirect_uris": addresses, "client_name": "Claude"}).encode())
        status, _, body = register([CALLBACK])
        self.assertEqual((status, json.loads(body)["client_id"]), (201, "claude"))
        for addresses in (["https://example.org/"], [], "x", None):
            self.assertEqual(register(addresses)[0], 400)
        self.assertEqual(self.raw("POST", "/oauth/register", b"[")[0], 400)
        self.assertEqual(self.raw("POST", "/oauth/register", b"x" * 30_000)[0], 413)

    def test_authorize(self):
        status, location = self.authorize()
        self.assertEqual(status, 303)
        self.assertTrue(location.startswith("/oauth/allow#claude="))
        # A wrong return address is never followed
        for address in ("https://example.org/", CALLBACK + "/x", None):
            self.assertEqual(self.authorize(redirect_uri=address), (400, ""))
        self.assertEqual(self.raw("GET", f"/oauth/authorize?redirect_uri={CALLBACK}&redirect_uri=https://example.org&client_id=a")[0], 400)
        for change in ({"code_challenge": None}, {"code_challenge": "short"}, {"code_challenge_method": "plain"}, {"code_challenge_method": None},
                       {"response_type": "token"}, {"resource": "https://example.org/mcp"}):
            status, location = self.authorize(**change)
            values = dict(urllib.parse.parse_qsl(location.split("?")[1]))
            self.assertTrue(location.startswith(CALLBACK + "?"), change)
            self.assertEqual((values["state"], values["iss"], "code" in values), ("st&te", URL, False))
            self.assertIn("error", values)
        # The page to allow is never shown inside another site
        _, headers, page = self.raw("GET", "/oauth/allow")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertIn(b"<html", page)
        self.assertIn("frame-ancestors 'self'", self.raw("GET", "/")[1]["Content-Security-Policy"])

    def test_allow_and_refuse(self):
        request = self.authorize()[1].split("#claude=")[1]
        answer = {"request": request, "allow": True, "debriefs": False}
        self.assertEqual(self.post("claude", answer)[0], 401)
        self.assertEqual(self.raw("POST", "/api/account/claude", json.dumps(answer).encode(), {"Cookie": self.david})[0], 403, "Another site cannot allow")
        for wrong in ({}, {**answer, "allow": "yes"}, {**answer, "debriefs": None}, {**answer, "request": 1}):
            self.assertEqual(self.post("claude", wrong, self.david)[0], 400)
        self.assertEqual(self.post("claude", answer, self.david)[0], 200)
        self.assertEqual(self.post("claude", answer, self.david)[0], 410, "Once")
        refused = self.allow(self.david, allow=False)
        self.assertEqual(refused, {"error": "access_denied", "state": "st&te", "iss": URL})
        self.assertIsNone(self.get(self.david)["account"]["claude"])

    def test_code(self):
        given = self.allow(self.david)
        self.assertEqual((given["state"], given["iss"]), ("st&te", URL))
        for change in ({"code_verifier": "w" * 50}, {"code_verifier": ""}, {"client_id": "other"}, {"redirect_uri": "https://example.org"}):
            self.assertEqual(self.exchange(self.allow(self.david)["code"], **change), (400, {"error": "invalid_grant"}))
        self.assertEqual(self.exchange(given["code"], resource="https://example.org")[1], {"error": "invalid_target"})
        status, tokens = self.exchange(given["code"])
        self.assertEqual((status, tokens["token_type"], tokens["scope"]), (200, "Bearer", "sessions"))
        self.assertTrue(self.works(tokens["access_token"]))
        # Used twice: what it opened is closed
        self.assertEqual(self.exchange(given["code"])[0], 400)
        self.assertFalse(self.works(tokens["access_token"]))
        self.assertEqual(self.token(grant_type="password")[1], {"error": "unsupported_grant_type"})
        self.assertEqual(self.raw("POST", "/oauth/token", b"\xff")[0], 400)
        # Nothing readable is stored
        self.connect(self.david)
        stored = str(self.database("SELECT * FROM claude_accesses"))
        for secret in tokens["refresh_token"].split("."):
            self.assertNotIn(secret, stored)

    def test_refresh(self):
        first = self.connect(self.david, debriefs=True)
        self.assertEqual(self.refresh(first["refresh_token"], client_id="other")[0], 400)
        status, second = self.refresh(first["refresh_token"])
        self.assertEqual((status, second["scope"]), (200, "sessions debriefs"))
        self.assertFalse(self.works(first["access_token"]))
        self.assertTrue(self.works(second["access_token"]))
        self.database("UPDATE claude_accesses SET until=?", int(time.time()) - 1)
        self.assertEqual(self.raw("POST", "/mcp", b"{}", {"Authorization": "Bearer " + second["access_token"]})[0], 401)
        third = self.refresh(second["refresh_token"])[1]
        # An old one comes back: someone copied it
        self.assertEqual(self.refresh(first["refresh_token"])[0], 400)
        self.assertFalse(self.works(third["access_token"]))
        self.assertEqual(self.refresh(third["refresh_token"])[0], 400)

    def test_end_of_the_access(self):
        def closed(tokens):
            self.assertFalse(self.works(tokens["access_token"]))
            self.assertEqual(self.refresh(tokens["refresh_token"])[0], 400)
        tokens = self.connect(self.bob)
        access = self.get(self.bob)["account"]["claude"]
        self.assertFalse(access["debriefs"])
        self.assertLess(abs(access["used"] / 1000 - time.time()), 60)
        # A new connection replaces the previous one
        other = self.connect(self.bob, debriefs=True)
        closed(tokens)
        self.assertTrue(self.get(self.bob)["account"]["claude"]["debriefs"])
        code = self.allow(self.bob)["code"]
        self.assertEqual(self.post("claudeend", {}, self.bob)[0], 200)
        closed(other)
        self.assertEqual(self.exchange(code)[0], 400, "Neither does a code not used yet")
        self.assertIsNone(self.get(self.bob)["account"]["claude"])
        # 90 days without use
        tokens = self.connect(self.bob)
        self.database("UPDATE claude_accesses SET used=?, until=?", int(time.time()) - 91 * 86400, int(time.time()) + 60)
        self.assertIsNone(self.get(self.bob)["account"]["claude"])
        closed(tokens)
        # Use puts the date forward
        tokens = self.connect(self.bob)
        self.database("UPDATE claude_accesses SET used=?", int(time.time()) - 80 * 86400)
        self.assertTrue(self.works(tokens["access_token"]))
        self.assertGreater(self.database("SELECT used FROM claude_accesses")[0][0], time.time() - 60)
        # Password changed, then reset
        code = self.allow(self.bob)["code"]
        self.bob = self.post("password", {"current": PASSWORD, "password": "another long one"}, self.bob)[2]
        closed(tokens)
        self.assertEqual(self.exchange(code)[0], 400)
        tokens = self.connect(self.bob)
        link = self.post("link", {"name": "bob"}, self.david)[1]["code"]
        self.bob = self.post("reset", {"code": link, "password": PASSWORD})[2]
        closed(tokens)
        # Account deactivated, then active again
        tokens = self.connect(self.bob)
        self.assertEqual(self.post("deactivate", {"name": "bob"}, self.david)[0], 200)
        closed(tokens)
        self.assertEqual(self.post("reactivate", {"name": "bob"}, self.david)[0], 200)
        closed(tokens)

    def test_each_key_opens_its_own_door(self):
        token = self.connect(self.david)["access_token"]
        message = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode()
        self.assertEqual(self.raw("POST", "/mcp", message, {"Cookie": self.david, **HEADER})[0], 401)
        key = {"Authorization": "Bearer " + token, **HEADER}
        self.assertEqual(self.raw("GET", "/api", headers=key)[0], 401)
        self.assertEqual(self.raw("GET", "/api", headers={"Cookie": "apnea_deck=" + token})[0], 401)
        self.assertEqual(self.raw("PUT", "/api/seances/a", b'{"id":"a"}', key)[0], 401)
        self.assertEqual(self.raw("POST", "/api/account/claudeend", b"{}", key)[0], 401)
        self.assertEqual(self.raw("POST", "/mcp", message, {**key, "Origin": "https://example.org"})[0], 403)
        self.assertEqual(self.raw("POST", "/mcp", message, {**key, "Origin": URL})[0], 200)

    def test_too_many_requests(self):
        token = self.connect(self.david)["access_token"]
        statuses = [self.ask(token, "tools/list")[0] for _ in range(122)]
        self.assertEqual((statuses[0], statuses[119], statuses[-1]), (200, 200, 429))
        self.assertTrue(self.works(self.connect(self.bob)["access_token"]), "Someone else is not held back")


class OidcConnectionTest(ClaudeCase):
    visit, leave, sign_in = (getattr(test_oidc.OidcTest, n) for n in ("visit", "leave", "sign_in"))

    def setUp(self):
        keys = tempfile.TemporaryDirectory()
        self.addCleanup(keys.cleanup)
        self.provider = FakeProvider(keys.name)
        self.addCleanup(self.provider.server_close)
        self.addCleanup(self.provider.shutdown)
        self.settings = {**ON, **self.provider.settings(URL)}
        super().setUp()

    def test_someone_without_a_password(self):
        place, _, browser = self.sign_in()
        self.assertEqual(place, "/#oidc=new")
        cookie = self.post("oidcnew", {"name": "carol"}, browser)[2]
        token = self.connect(cookie)["access_token"]
        self.assertTrue(self.works(token))
        self.assertIsNotNone(self.get(cookie)["account"]["claude"])
        # Signing out of a device does not end the access of Claude: "My account" does
        self.post("logout", {}, cookie)
        self.assertTrue(self.works(token))


class ProtocolTest(ClaudeCase):
    def test_newest_version(self):
        token = self.connect(self.david)["access_token"]
        status, answer = self.ask(token, "server/discover")
        result = answer["result"]
        self.assertEqual((status, result["resultType"], result["supportedVersions"][0]), (200, "complete", MODERN))
        self.assertEqual(result["_meta"][META + "serverInfo"]["name"], "apnea-deck")
        for word in ("hyperventilation", "supervision", "recoveries", "health", "certification"):
            self.assertIn(word, result["instructions"])
        result = self.ask(token, "tools/list")[1]["result"]
        self.assertEqual(result["cacheScope"], "private")
        self.assertNotIn("list_debriefs", [t["name"] for t in result["tools"]])
        self.assertFalse(any(t["annotations"]["destructiveHint"] for t in result["tools"]))
        for headers, code in (({"MCP-Protocol-Version": None}, -32020), ({"MCP-Protocol-Version": "2025-11-25"}, -32020), ({"Mcp-Method": None}, -32020),
                              ({"Mcp-Method": "ping"}, -32020)):
            status, answer = self.ask(token, "tools/list", headers=headers)
            self.assertEqual((status, answer["error"]["code"]), (400, code), headers)
        call = {"name": "list_sessions", "arguments": {}}
        self.assertEqual(self.ask(token, "tools/call", call, {"Mcp-Name": "other"})[1]["error"]["code"], -32020)
        self.assertEqual(self.ask(token, "tools/call", call, {"Mcp-Name": "=?base64?" + base64.b64encode(b"list_sessions").decode() + "?="})[0], 200)
        self.assertEqual(self.ask(token, "tools/call", {"name": "delete_session"})[1]["error"]["code"], -32602)
        for method in ("ping", "initialize", "resources/list"):
            status, answer = self.ask(token, method)
            self.assertEqual((status, answer["error"]["code"]), (404, -32601))

    def old(self, token, body, version="2025-11-25"):
        headers = {"Authorization": "Bearer " + token, **({"MCP-Protocol-Version": version} if version else {})}
        status, _, answer = self.raw("POST", "/mcp", body if isinstance(body, bytes) else json.dumps(body).encode(), headers)
        return status, json.loads(answer) if answer else None

    def test_version_with_a_handshake(self):
        token = self.connect(self.david)["access_token"]
        for asked, given in (("2025-11-25", "2025-11-25"), ("2025-06-18", "2025-06-18"), ("2024-01-01", "2025-11-25")):
            start = {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": asked, "capabilities": {}, "clientInfo": {}}}
            result = self.old(token, start, None)[1]["result"]
            self.assertEqual(result["protocolVersion"], given)
            self.assertIn("hyperventilation", result["instructions"])
        self.assertEqual(self.old(token, {"jsonrpc": "2.0", "method": "notifications/initialized"}), (202, None))
        self.assertEqual(self.old(token, {"jsonrpc": "2.0", "id": "a", "method": "ping"}), (200, {"jsonrpc": "2.0", "id": "a", "result": {}}))
        result = self.old(token, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_sessions"}})[1]["result"]
        self.assertFalse(result["isError"])
        self.assertNotIn("resultType", result)
        self.assertEqual(self.old(token, {"jsonrpc": "2.0", "id": 2, "method": "other"})[1]["error"]["code"], -32601)
        self.assertEqual(self.old(token, {"jsonrpc": "2.0", "id": 2, "method": "ping"}, "1999-01-01")[1]["error"]["code"], -32022)
        for wrong in (b"{", b"[" * 100_000, b"[]", b'"a"', b'{"jsonrpc":"2.0","id":1}', b'{"jsonrpc":"2.0","id":null,"method":"ping"}',
                      b'{"jsonrpc":"2.0","id":1,"method":"ping","params":[]}', b"\xff"):
            self.assertEqual(self.old(token, wrong)[0], 400, wrong[:40])


class ReadingTest(ClaudeCase):
    def test_only_ones_own(self):
        """The administrator manages the site, but Claude sees no more for them."""
        self.post("appoint", {"name": "bob"}, self.david)
        for cookie, name in ((self.david, "david"), (self.bob, "bob")):
            self.put(cookie, {"id": "s", "titre": "Session of " + name, "public": True, "disc": "statique", "enc": "Someone", "debut": "21:00", "fin": "22:00",
                              "date": "2027-02-01", "ex": [{"id": "e", "nom": "X", "min": 5, "lignes": ["a"], "other": "hidden"}]})
            self.put(cookie, {"id": "x", "nom": "Exercise of " + name, "cat": "Autre", "min": 5, "lignes": []}, kind="biblio")
            self.put(cookie, {"id": "c", "titre": "Cycle of " + name, "seances": [{"s": "s", "t": 1}, {"s": "gone", "t": 1}]}, kind="cycles")
        for cookie, name, other in ((self.david, "david", "bob"), (self.bob, "bob", "david")):
            token = self.connect(cookie)["access_token"]
            everything = self.tool(token, "list_sessions")
            self.assertEqual(everything["cycles"], [{"id": "c", "titre": "Cycle of " + name, "sessions": ["s"]}])
            read = [everything, self.tool(token, "get_session", id="s"), self.tool(token, "list_exercises", language="fr", search="exercise of"),
                    self.tool(token, "list_templates", language="fr"), self.tool(token, "list_proposals"), self.tool(token, "get_level_goals")]
            self.assertIn("Exercise of " + name, str(read))
            for hidden in ("of " + other, "Someone", "enc", "hidden", "public"):
                self.assertNotIn(hidden, str(read))
            proposal = self.tool(token, "propose_session", language="fr", session=session())["id"]
            self.assertEqual([p["id"] for p in self.get(cookie)["proposals"]], [proposal])
        self.assertIn("No proposal", self.tool(token, "correct_proposal", language="fr", session=session(), id=self.get(self.david)["proposals"][0]["id"]))

    def test_sessions_by_date(self):
        token = self.connect(self.bob)["access_token"]
        for i, day in enumerate((None, "2027-01-10", "2027-02-10", "2027-03-10")):
            self.put(self.bob, {"id": f"s{i}", "titre": "T", **({"date": day} if day else {})})

        def found(**arguments):
            return [s["id"] for s in self.tool(token, "list_sessions", **arguments)["sessions"]]
        self.assertEqual(found(), ["s3", "s2", "s1", "s0"])
        self.assertEqual(found(since="2027-02-01"), ["s3", "s2"])
        self.assertEqual(found(until="2027-02-10"), ["s2", "s1"])
        self.assertEqual(found(limit=1), ["s3"])
        self.assertIn("date", self.tool(token, "list_sessions", since="x"))
        self.assertIn("unknown field", self.tool(token, "list_sessions", owner=1))
        self.assertIn("No session", self.tool(token, "get_session", id=["s0"]))

    def test_debriefs(self):
        self.put(self.bob, {
            "id": "b", "src": "s", "titre": "T", "disc": "statique", "enc": "Someone", "t0": 1_800_000_000_000, "reelFin": 1_800_000_600_000, "note": "Calm",
            "inc": [{"t": 1_800_000_100_000, "n": "Secret"}],
            "et": [{"nom": "A", "cat": "Statique", "pmin": 10, "dr": 12, "st": "modifie", "fait": "Longer", "inc": "Secret"}, {"nom": "B", "st": "passe", "pmin": 5}]},
            kind="bilans")
        token = self.connect(self.bob)["access_token"]
        self.assertIn("not allowed", self.tool(token, "list_debriefs"))
        token = self.connect(self.bob, debriefs=True)["access_token"]
        self.assertIn("list_debriefs", str(self.ask(token, "tools/list")[1]))
        debrief, = self.tool(token, "list_debriefs")["debriefs"]
        self.assertEqual(debrief["steps"][0], {"nom": "A", "cat": "Statique", "status": "modifie", "planned_minutes": 10, "real_minutes": 12, "remark": "Longer"})
        self.assertEqual((debrief["steps"][1]["real_minutes"], debrief["note"], debrief["session"]), (0, "Calm", "s"))
        for hidden in ("Secret", "Someone", "inc"):
            self.assertNotIn(hidden, str(debrief))

    def test_library(self):
        token = self.connect(self.bob)["access_token"]
        exercises = self.tool(token, "list_exercises", language="en")
        self.assertGreater(len(exercises["exercises"]), 20)
        self.assertEqual(exercises["not_shown"], 0)
        name = exercises["exercises"][3]["nom"]
        templates = self.tool(token, "list_templates", language="fr", type="statique")["templates"]
        self.assertTrue(templates and all(t["disc"] == "statique" for t in templates))
        whole = self.tool(token, "get_template", language="fr", source="provided", id=templates[0]["id"])
        self.assertEqual(whole["minutes_planned"], templates[0]["minutes_planned"])
        self.assertTrue(whole["ex"][0]["lignes"])
        # What the administrator hides, deletes or changes
        self.post("template", {"id": templates[0]["id"], "hidden": True}, self.david)
        self.database("INSERT INTO provided_exercises VALUES('type-4', NULL, 1)")
        self.database("INSERT INTO hidden_templates VALUES(?) ON CONFLICT DO NOTHING", templates[0]["id"])
        self.database("INSERT INTO levels VALUES('ZZ', ?)", json.dumps({"nom": "New", "dist": 10}))
        self.assertIn("No session template", self.tool(token, "get_template", language="fr", source="provided", id=templates[0]["id"]))
        self.assertNotIn(name, [e["nom"] for e in self.tool(token, "list_exercises", language="en")["exercises"]])
        self.assertIn("ZZ", [level["code"] for level in self.tool(token, "get_level_goals")["levels"]])


class ProposalTest(ClaudeCase):
    def setUp(self):
        super().setUp()
        self.key = self.connect(self.bob)["access_token"]

    def propose(self, **changes):
        return self.tool(self.key, "propose_session", language="fr", session=session(**changes))

    def test_review(self):
        item = self.propose(note="Note", prep=3, couloirs=1, nageurs=8)
        self.assertEqual((item["minutes_planned"], item["minutes_of_the_time_slot"]), (18, 90))
        stored = self.get(self.bob)
        # Apart from the sessions, so an earlier page does not show it
        self.assertEqual(stored["seances"], [])
        proposal = stored["proposals"][0]["session"]
        self.assertEqual((proposal["id"], proposal["net"], proposal["prep"], proposal["nageurs"], "couloirs" in proposal), (item["id"], 1, 3, 8, False))
        for path in ("/api/public", "/api/public/bob/" + item["id"], "/api/versions/seances/" + item["id"]):
            self.assertNotIn("Apnées courtes", str(self.get(self.bob, path)))
        # Corrected while it waits
        corrected = self.tool(self.key, "correct_proposal", language="fr", id=item["id"], session=session(titre="Better"))
        self.assertEqual(corrected["id"], item["id"])
        self.assertEqual(self.tool(self.key, "list_proposals")["proposals"][0]["titre"], "Better")
        # Reviewed on a phone that had the first version: that one is kept
        self.assertEqual(self.put(self.bob, proposal), 200)
        stored = self.get(self.bob)
        self.assertEqual((stored["proposals"], stored["seances"]), ([], [proposal]))
        self.assertIn("No proposal", self.tool(self.key, "correct_proposal", language="fr", id=item["id"], session=session()))
        self.assertEqual(self.get(self.bob)["seances"], [proposal])
        self.assertEqual(self.get(self.david, "/api/public"), [])

    def test_delete(self):
        item = self.propose()
        self.assertEqual(self.put(self.bob, item, kind="propositions"), 403, "Only Claude proposes")
        self.assertEqual(self.put(self.david, item, kind="propositions", method="DELETE"), 200)
        self.assertEqual(len(self.get(self.bob)["proposals"]), 1, "Not the one of someone else")
        self.assertEqual(self.put(self.bob, item, kind="propositions", method="DELETE"), 200)
        self.assertEqual(self.get(self.bob)["proposals"], [])

    def test_introduction(self):
        source = json.loads((SERVER.parent / "provided.json").read_text(encoding="utf-8"))["exercises"][0]
        for language in ("fr", "en"):
            self.tool(self.key, "propose_session", language=language, session=session())
            first = self.get(self.bob)["proposals"][-1]["session"]["ex"][0]
            self.assertEqual((first["nom"], first["lignes"], first["min"]), (source[language]["nom"], source[language]["lignes"], source["min"]))
            self.assertTrue(any(line.startswith("! ") for line in first["lignes"]))
        for name in ("Introduction", " INTRODUCTION "):
            self.assertIn("introduction", self.propose(ex=[exercise(nom=name), exercise()]))

    def test_changed_introduction(self):
        source = json.loads((SERVER.parent / "provided.json").read_text(encoding="utf-8"))["exercises"][0]
        new = {**source, "min": 7, "fr": {"nom": "Accueil", "lignes": ["Texte", "! Consigne du club"]}, "en": {"nom": "", "lignes": []}}
        self.database("INSERT INTO provided_exercises VALUES('type-1', ?, 0)", json.dumps(new))
        self.tool(self.key, "propose_session", language="en", session=session())
        first = self.get(self.bob)["proposals"][0]["session"]["ex"][0]
        self.assertEqual((first["nom"], first["min"], first["lignes"]), ("Accueil", 7, ["Texte", "! Consigne du club"]), "Never without its instructions")

    def test_cycle(self):
        answer = self.tool(self.key, "propose_cycle", language="fr", titre="Hiver", but="Progresser", sessions=[session(titre=f"S{i}", date=f"2027-02-0{i}") for i in (1, 2, 3)])
        ids = [s["id"] for s in answer["sessions"]]
        self.assertEqual(ids, sorted(ids))
        stored = self.get(self.bob)
        self.assertEqual(stored["cycles"], [])
        cycles = [p["cycle"] for p in stored["proposals"]]
        self.assertEqual((cycles[0]["titre"], cycles[0]["but"], cycles[1:]), ("Hiver", "Progresser", cycles[:1] * 2))
        self.assertEqual(ids, [f"{cycles[0]['id']}-0{i}" for i in (1, 2, 3)])
        self.tool(self.key, "correct_proposal", language="fr", id=ids[1], session=session(titre="S2b"))
        self.assertEqual(self.get(self.bob)["proposals"][1]["cycle"], cycles[0])
        # One wrong session, and none is stored
        self.assertIn("sessions[1].titre", self.tool(self.key, "propose_cycle", language="fr", titre="X", sessions=[session(), session(titre="")]))
        self.assertIn("1 to 20", self.tool(self.key, "propose_cycle", language="fr", titre="X", sessions=[session()] * 21))
        self.assertEqual(len(self.get(self.bob)["proposals"]), 3)

    def test_refused_values(self):
        series = {"t": "series", "n": 4, "durs": [60], "repos": [90]}
        self.propose(ex=[exercise(ch=series)])
        ok = self.get(self.bob)["proposals"][0]["session"]["ex"][1]
        self.assertEqual(ok["ch"], {**series, "bin": False})
        self.assertIsInstance(self.propose(niv=["AC"], date="2027-02-28", ex=[exercise(ch={"t": "distances", "n": 4, "dists": [25], "insp": [5]}), exercise(ch=None, mep=0)]), dict)
        count = len(self.get(self.bob)["proposals"])
        for changes in (
            {"titre": ""}, {"titre": "x" * 201}, {"titre": "a\nb"}, {"titre": None}, {"disc": "deux"}, {"debut": "25:00"}, {"debut": "9:00"}, {"date": "2027-02-30"},
            {"date": 20270201}, {"niv": ["nope"]}, {"niv": "AC"}, {"note": "x" * 1001}, {"nageurs": 0}, {"nageurs": True}, {"prep": 31}, {"t25": 1.5},
            {"ex": []}, {"ex": [exercise()] * 100}, {"ex": ["x"]}, {"public": True}, {"enc": "Someone"}, {"secu": {}}, {"id": "a"}, {"net": 0},
            {"ex": [exercise(nom="")]}, {"ex": [exercise(cat="Other")]}, {"ex": [exercise(min=0)]}, {"ex": [exercise(min=241)]}, {"ex": [exercise(id="a")]},
            {"ex": [exercise(lignes="x")]}, {"ex": [exercise(lignes=["!"])]}, {"ex": [exercise(lignes=["a\nb"])]}, {"ex": [exercise(lignes=["\ud800"])]},
            {"ex": [exercise(ch={"t": "other"})]}, {"ex": [exercise(ch={"t": []})]}, {"ex": [exercise(ch={**series, "n": 0})]}, {"ex": [exercise(ch={**series, "durs": []})]},
            {"ex": [exercise(ch={**series, "durs": [0]})]}, {"ex": [exercise(ch={**series, "repos": []})]}, {"ex": [exercise(ch={**series, "x": 1})]},
            {"ex": [exercise(ch=series, min=5)]}, {"ex": [exercise(ch={"t": "distances", "n": 4, "dists": [25]})]},
            {"ex": [exercise(ch={"t": "distances", "n": 4, "dists": [25], "insp": [5], "inter": [60]})]}, {"ex": [exercise(ch={"t": "departs", "n": 2})]},
            {"ex": [exercise(ch={"t": "pause", "dur": 10, "avant": 5})]},
        ):
            self.assertIsInstance(self.propose(**changes), str, changes)
        self.assertIn("fr or en", self.tool(self.key, "propose_session", language="de", session=session()))
        self.assertIn("missing", self.tool(self.key, "propose_session", language="fr"))
        self.assertIn("too long", self.propose(ex=[exercise(lignes=["x" * 1000] * 100), exercise(lignes=["x" * 1000] * 100)]))
        self.assertEqual(len(self.get(self.bob)["proposals"]), count)

    def test_limits(self):
        for _ in range(2):
            self.assertIsInstance(self.tool(self.key, "propose_cycle", language="fr", titre="C", sessions=[session()] * 20), dict)
        self.assertIn("40 proposals", self.tool(self.key, "propose_cycle", language="fr", titre="C", sessions=[session()] * 11))
        self.assertIsInstance(self.tool(self.key, "propose_cycle", language="fr", titre="C", sessions=[session()] * 10), dict)
        self.assertIn("at most", self.propose())
        for item in self.get(self.bob)["proposals"]:
            self.put(self.bob, item, kind="propositions", method="DELETE", owner=self.get(self.bob)["account"]["id"])
        for count in (20, 20, 10):
            self.assertIsInstance(self.tool(self.key, "propose_cycle", language="fr", titre="C", sessions=[session()] * count), dict)
        self.assertIn("a day", self.tool(self.key, "correct_proposal", language="fr", id=self.get(self.bob)["proposals"][0]["id"], session=session()))
        self.database("UPDATE claude_writes SET day='2027-01-01'")
        self.assertIn("status", self.tool(self.key, "correct_proposal", language="fr", id=self.get(self.bob)["proposals"][0]["id"], session=session()))

    def test_storage_of_the_account(self):
        account = self.get(self.bob)["account"]["id"]
        self.propose()
        self.database("INSERT INTO items(kind, id, content, updated, owner) WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<499) "
                      "SELECT 'biblio', 'x' || x, '{}', '', ? FROM c", account)
        self.assertIn("full", self.propose())
        self.assertEqual(self.put(self.bob, {"id": "new"}), 507, "The proposals count")
        # A review does not add anything, so it still works
        self.assertEqual(self.put(self.bob, self.get(self.bob)["proposals"][0]["session"]), 200)

