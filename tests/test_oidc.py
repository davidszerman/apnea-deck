"""Sign-in with an identity provider, with a fake one. Run with: python -m unittest discover tests"""
import json
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server
from fake_oidc import SECRET, FakeProvider
from fake_smtp import FakeSmtp
from test_server import PASSWORD, SERVER

PUBLIC = "https://apnea.example.org"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class OidcTest(test_server.ServerCase):
    post, admin_code, admin, get, put = (
        getattr(test_server.AccountsTest, name) for name in ("post", "admin_code", "admin", "get", "put"))

    def setUp(self):
        keys = tempfile.TemporaryDirectory()
        self.addCleanup(keys.cleanup)
        self.provider = FakeProvider(keys.name)
        self.addCleanup(self.provider.server_close)
        self.addCleanup(self.provider.shutdown)
        self.settings = {**self.provider.settings(PUBLIC), "APNEA_DECK_REGISTRATION": "open"}
        super().setUp()

    def visit(self, url, cookie=""):
        """Status, address to go to, and cookie, without following the redirection."""
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect, urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
        try:
            with opener.open(urllib.request.Request(url, headers={"Cookie": cookie})) as r:
                return r.status, "", ""
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers.get("Location", ""), (error.headers.get("Set-Cookie") or "").split(";")[0]

    def leave(self, action="oidc", body=None, cookie=""):
        """Go to the provider. Returns its answer, for this server, and the cookie of the browser."""
        status, answer, browser = self.post(action, body or {}, cookie)
        self.assertEqual(status, 200)
        back = self.visit(answer["url"])[1]
        self.assertTrue(back.startswith(PUBLIC + "/oidc/callback?"))
        return self.url + back.removeprefix(PUBLIC), browser

    def sign_in(self, person="person-1"):
        """Returns where the page is sent, the login cookie and the one of the browser."""
        self.provider.person = person
        back, browser = self.leave()
        status, place, cookie = self.visit(back, browser)
        self.assertEqual(status, 303)
        return place, cookie, browser

    def link(self, cookie, person, session=None):
        self.provider.person = person
        back, browser = self.leave("oidclink", {"current": PASSWORD}, cookie)
        return self.visit(back, f"{browser}; {cookie if session is None else session}")[1]

    def database(self, query, *values):
        db = sqlite3.connect(Path(self.folder.name) / "apnea-deck.db")
        with db:
            rows = db.execute(query, values).fetchall()
        db.close()
        return rows

    def test_first_sign_in_when_registration_is_open(self):
        self.assertEqual(json.loads(self.request("GET", "/api")[1])["oidc"], "Authentik")
        self.assertEqual(self.sign_in()[0], "/#oidc=new")
        self.assertEqual(self.post("oidcnew", {"name": "bob"}, self.sign_in()[2])[0], 503, "The administrator comes first")
        david = self.admin()
        place, cookie, browser = self.sign_in()
        self.assertEqual((place, cookie), ("/#oidc=new", ""))
        asked = self.provider.asked[-1]
        self.assertEqual((asked["scope"], asked["code_challenge_method"]), ("openid", "S256"))
        self.assertEqual(self.post("oidcnew", {"name": "bob"})[0], 403, "Only in the browser that signed in")
        self.assertEqual(self.post("oidcnew", {"name": "x"}, browser)[0], 400)
        self.assertEqual(self.post("oidcnew", {"name": "david"}, browser)[0], 409)
        status, _, bob = self.post("oidcnew", {"name": "Bob"}, browser)
        self.assertEqual(status, 200)
        self.assertEqual(self.post("oidcnew", {"name": "eve"}, browser)[0], 403, "Once")
        account = self.get(bob)["account"]
        self.assertEqual((account["name"], account["admin"]), ("bob", False))
        self.assertEqual(account["oidc"], {"name": "Authentik", "linked": True, "password": False})
        self.assertEqual(self.put(bob, {"id": "a", "titre": "Mine"}), 200)
        place, again, _ = self.sign_in()
        self.assertEqual((place, self.get(again)["seances"]), ("/", [{"id": "a", "titre": "Mine"}]))
        self.assertEqual(self.sign_in("person-2")[0], "/#oidc=new", "Someone else is not Bob")
        # Only the address of the provider and the identifier are kept
        self.assertEqual(self.database("SELECT issuer, subject FROM identities"), [(self.provider.issuer.rstrip("/"), "person-1")])
        stored = b"".join(f.read_bytes() for f in Path(self.folder.name).iterdir())
        self.assertNotIn(b"private@example.org", stored)
        # No password: it cannot be guessed, and the link stays until there is one
        self.assertEqual(self.post("login", {"name": "bob", "password": PASSWORD})[0], 403)
        self.assertEqual(self.post("oidcunlink", {}, bob)[0], 409)
        code = self.post("link", {"name": "bob"}, david)[1]["code"]
        bob = self.post("reset", {"code": code, "password": PASSWORD})[2]
        self.assertEqual(self.post("oidcunlink", {}, bob)[0], 200)
        self.assertEqual(self.get(bob)["account"]["oidc"]["linked"], False)
        self.assertEqual(self.post("login", {"name": "bob", "password": PASSWORD})[0], 200)

    def test_approval(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        keys = folder.name
        mail = FakeSmtp(keys)
        self.addCleanup(mail.server_close)
        self.addCleanup(mail.shutdown)
        both = Path(keys) / "both.pem"
        both.write_bytes(mail.certificate.read_bytes() + self.provider.certificate.read_bytes())
        self.restart(**{**mail.settings(PUBLIC), **self.settings, "SSL_CERT_FILE": str(both), "APNEA_DECK_REGISTRATION": "approval"})
        david = self.admin()
        self.database("INSERT INTO emails(account, address, lang) VALUES(1, 'david@example.org', 'fr')")
        self.assertEqual(self.post("oidcnew", {"name": "bob"}, self.sign_in()[2])[:2], (202, {"ok": True, "active": False}))
        self.assertEqual(mail.next()[:2], ("david@example.org", "Un compte Apnea Deck attend votre activation"))
        self.assertEqual(self.sign_in()[:2], ("/#oidc=waiting", ""))
        self.post("activate", {"name": "bob"}, david)
        self.assertEqual(self.get(self.sign_in()[1])["account"]["name"], "bob")
        # Refusing also forgets the identity
        self.assertEqual(self.post("oidcnew", {"name": "eve"}, self.sign_in("person-2")[2])[0], 202)
        self.assertEqual(self.post("refuse", {"name": "eve"}, david)[0], 200)
        self.assertEqual(self.sign_in("person-2")[0], "/#oidc=new")

    def test_registration_closed(self):
        self.restart(**{**self.settings, "APNEA_DECK_REGISTRATION": "closed"})
        david = self.admin()
        place, _, browser = self.sign_in()
        self.assertEqual(place, "/#oidc=none")
        self.assertEqual(self.post("oidcnew", {"name": "bob"}, browser)[0], 403)
        self.assertEqual(self.link(david, "person-1"), "/#oidc=linked")
        self.assertTrue(self.get(self.sign_in()[1])["account"]["admin"])

    def test_link(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        self.assertEqual(self.post("oidclink", {"current": PASSWORD})[0], 401)
        self.assertEqual(self.post("oidclink", {"current": "wrong"}, bob)[0], 403)
        for session in ("", david):
            self.assertEqual(self.link(bob, "person-1", session), "/#oidc=failed", "Signed out, or another account, in the meantime")
        self.assertEqual(self.link(bob, "person-1"), "/#oidc=linked")
        self.assertEqual(self.link(david, "person-1"), "/#oidc=taken")
        self.assertEqual(self.get(self.sign_in()[1])["account"]["name"], "bob")
        # An account that is linked to a previous provider can be linked to the new one
        self.database("UPDATE identities SET issuer='https://old.example.org'")
        self.assertFalse(self.get(bob)["account"]["oidc"]["linked"])
        self.assertEqual(self.sign_in()[0], "/#oidc=new")
        self.assertEqual(self.link(bob, "person-1"), "/#oidc=linked")

    def test_refused_returns(self):
        self.admin()
        back, browser = self.leave()
        changed = back.replace("state=", "state=x")
        for url, cookie in ((changed, browser), (back, ""), (self.url + "/oidc/callback", browser)):
            self.assertEqual(self.visit(url, cookie), (303, "/#oidc=failed", ""))
        self.assertEqual(self.visit(back, browser)[1], "/#oidc=failed", "Tried in another browser: used up")
        back, browser = self.leave()
        self.assertEqual(self.visit(back, browser)[1], "/#oidc=new")
        self.assertEqual(self.visit(back, browser)[1], "/#oidc=failed", "Once")
        back, browser = self.leave()
        other = back.replace(urllib.parse.quote_plus(self.provider.issuer), "https%3A%2F%2Fother.example.org")
        self.assertNotEqual(other, back)
        self.assertEqual(self.visit(other, browser)[1], "/#oidc=failed")
        self.assertEqual(self.sign_in(None)[0], "/#oidc=failed", "Refused by the person")
        now = int(time.time())
        for change in (
            {"iss": "https://other.example.org"}, {"aud": "other"}, {"aud": ["other"]}, {"aud": ["apnea-deck", "other"]},
            {"azp": "other"}, {"exp": now - 120}, {"exp": None}, {"iat": now + 600}, {"nonce": "other"}, {"nonce": None},
            {"sub": ""}, {"sub": 3}, {"sub": "x" * 256},
        ):
            self.provider.change = change
            self.assertEqual(self.sign_in()[:2], ("/#oidc=failed", ""), change)
        self.provider.change = {"aud": ["apnea-deck", "other"], "azp": "apnea-deck"}
        self.assertEqual(self.sign_in()[0], "/#oidc=new")
        self.provider.redirect_token = True
        self.assertEqual(self.sign_in()[0], "/#oidc=failed", "The secret does not follow a redirection")

    def test_secret_in_the_form(self):
        self.provider.method = "client_secret_post"
        self.assertEqual(self.sign_in()[0], "/#oidc=new")

    def test_provider_down(self):
        david = self.admin()
        self.assertEqual(self.post("oidc", {})[0], 200)
        for wrong in ({"APNEA_DECK_OIDC_ISSUER": "https://localhost:1/app/"}, {"SSL_CERT_FILE": "/dev/null"},
                      {"APNEA_DECK_OIDC_ISSUER": self.provider.issuer + "x"}):
            self.restart(**{**self.settings, **wrong})
            self.assertEqual(self.post("oidc", {})[0], 502, wrong)
            self.assertEqual(self.get(david)["account"]["name"], "david")
            self.assertEqual(self.post("login", {"name": "david", "password": PASSWORD})[0], 200)

    def test_deactivate(self):
        david = self.admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD})[2]
        self.assertEqual(self.link(bob, "person-1"), "/#oidc=linked")
        shared = {"id": "a", "titre": "Public", "public": True}
        self.put(bob, shared)
        code = self.post("link", {"name": "bob"}, david)[1]["code"]
        self.assertEqual(self.post("deactivate", {"name": "bob"}, bob)[0], 403)
        self.assertEqual(self.post("deactivate", {"name": "david"}, david)[0], 404, "Not oneself")
        self.assertEqual(self.post("reactivate", {"name": "bob"}, david)[0], 404)
        self.assertEqual(self.post("deactivate", {"name": "bob"}, david)[0], 200)
        self.assertEqual(self.get(bob), 401)
        self.assertEqual(self.post("login", {"name": "bob", "password": PASSWORD})[0], 410)
        self.assertEqual(self.post("login", {"name": "bob", "password": "wrong"})[0], 403, "Only its owner learns it")
        self.assertEqual(self.sign_in()[:2], ("/#oidc=off", ""))
        self.assertEqual(self.post("reset", {"code": code, "password": PASSWORD})[0], 403)
        for action in ("refuse", "activate", "link", "deactivate"):
            self.assertEqual(self.post(action, {"name": "bob"}, david)[0], 404, action)
        self.assertEqual([(a["name"], a["active"], a["disabled"]) for a in self.get(david, "/api/accounts")],
                         [("david", True, False), ("bob", False, True)])
        self.assertEqual(self.get("", "/api/public"), [], "Hidden until it is reactivated")
        self.assertEqual(self.post("reactivate", {"name": "bob"}, david)[0], 200)
        self.assertEqual(self.get("", "/api/public"), [{"by": "bob", "session": shared}])
        self.assertEqual(self.get(bob), 401, "Its devices sign in again")
        self.assertEqual(self.post("reset", {"code": code, "password": PASSWORD})[0], 403)
        self.assertEqual(self.get(self.sign_in()[1])["seances"], [shared])

    def test_off(self):
        self.restart(APNEA_DECK_ACCOUNTS="1")
        david = self.admin()
        self.assertIsNone(json.loads(self.request("GET", "/api")[1])["oidc"])
        self.assertNotIn("oidc", self.get(david)["account"])
        self.assertEqual(self.request("GET", "/oidc/callback?code=a&state=b")[0], 404)
        for action in ("oidc", "oidcnew", "oidclink", "oidcunlink"):
            self.assertEqual(self.post(action, {"name": "bob"}, david)[0], 403, action)

    def test_database_of_1_5(self):
        david = self.admin()
        self.process.kill()
        self.process.wait()
        self.database("DROP TABLE identities")
        self.database("ALTER TABLE accounts DROP COLUMN disabled")
        self.start(**self.settings)
        self.assertEqual(self.get(david)["account"]["oidc"], {"name": "Authentik", "linked": False, "password": True})

    def test_incomplete_settings(self):
        self.process.kill()
        for change in (
            {"APNEA_DECK_URL": ""}, {"APNEA_DECK_URL": "http://apnea.example.org"}, {"APNEA_DECK_URL": "http://localhost.example.org"},
            {"APNEA_DECK_OIDC_ISSUER": ""}, {"APNEA_DECK_OIDC_ISSUER": "http://auth.example.org"}, {"APNEA_DECK_OIDC_CLIENT_ID": ""},
            {"APNEA_DECK_OIDC_CLIENT_SECRET": ""}, {"APNEA_DECK_OIDC_NAME": "x" * 41}, {"APNEA_DECK_ACCOUNTS": "0"},
        ):
            done = subprocess.run([sys.executable, "-B", str(SERVER)], env={**self.env, **change}, capture_output=True, text=True, timeout=10)
            self.assertEqual(done.returncode, 1, change)
            self.assertIn("APNEA_DECK_", done.stderr)
            self.assertNotIn(SECRET, done.stderr)


if __name__ == "__main__":
    unittest.main()
