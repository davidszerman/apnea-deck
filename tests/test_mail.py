"""Account e-mails, with a fake SMTP server. Run with: python -m unittest discover tests"""
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server
from fake_smtp import SECRET, FakeSmtp
from test_server import PASSWORD, SERVER

PUBLIC = "https://apnea.example.org"


class MailTest(test_server.ServerCase):
    # Borrowed one by one: inheriting from AccountsTest would run its tests again
    post, admin_code, admin, get, put = (
        getattr(test_server.AccountsTest, name) for name in ("post", "admin_code", "admin", "get", "put"))
    implicit = False

    def setUp(self):
        keys = tempfile.TemporaryDirectory()
        self.addCleanup(keys.cleanup)
        self.mail = FakeSmtp(keys.name, self.implicit)
        self.addCleanup(self.mail.server_close)
        self.addCleanup(self.mail.shutdown)
        self.settings = self.mail.settings(PUBLIC)
        super().setUp()

    def code(self, text, kind):
        return re.search(rf"^{re.escape(PUBLIC)}/#{kind}=([\w-]+)$", text, re.M)[1]

    def confirmed_admin(self):
        david = self.admin()
        body = {"email": "david@example.org", "current": PASSWORD, "lang": "fr"}
        self.assertEqual(self.post("email", body, david)[0], 200)
        self.confirm()
        return david

    def confirm(self):
        text = self.mail.next()[2]
        self.assertEqual(self.post("confirm", {"code": self.code(text, "mail")})[0], 200)

    def quiet(self):
        """Nothing was sent."""
        time.sleep(0.5)
        self.assertEqual(self.mail.received, [])

    def change(self, script, *values):
        db = sqlite3.connect(Path(self.folder.name) / "apnea-deck.db")
        with db:
            db.execute(script, values)
        db.close()

    def test_registration_with_approval(self):
        david = self.confirmed_admin()
        bob = {"name": "bob", "password": PASSWORD, "email": "Bob@example.org", "lang": "en"}
        self.assertEqual(self.post("register", bob)[0], 202)
        recipient, subject, text = self.mail.next()
        self.assertEqual((recipient, subject), ("Bob@example.org", "Your Apnea Deck account has been created"))
        self.assertIn("still has to activate", text)
        to_admin = self.mail.next()
        self.assertEqual(to_admin[:2], ("david@example.org", "Un compte Apnea Deck attend votre activation"))
        self.assertIn("Le compte bob attend", to_admin[2])
        self.post("forgot", {"name": "bob"})
        self.quiet()
        code = self.code(text, "mail")
        self.assertEqual(self.post("confirm", {"code": code})[0], 200)
        self.assertEqual(self.post("confirm", {"code": code})[0], 403, "A link works once")
        self.post("forgot", {"name": "bob"})
        self.quiet()  # Still waiting for the administrator
        self.assertTrue(self.post("activate", {"name": "bob"}, david)[1]["told"])
        self.assertEqual(self.mail.next()[1], "Your Apnea Deck account is active")
        # Without a confirmed address, the administrator is told to do it by hand
        self.post("register", {**bob, "name": "eve", "email": "eve@example.org"})
        self.mail.next(), self.mail.next()
        self.assertFalse(self.post("activate", {"name": "eve"}, david)[1]["told"])
        self.post("register", {"name": "carol", "password": PASSWORD, "email": "carol@example.org"})
        self.assertEqual(self.post("refuse", {"name": "carol"}, david)[0], 200)
        db = sqlite3.connect(Path(self.folder.name) / "apnea-deck.db")
        self.assertEqual(db.execute("SELECT count(*) FROM emails WHERE pending='carol@example.org'").fetchone()[0], 0)
        db.close()

    def test_open_registration_and_forgotten_password(self):
        self.restart(**self.settings, APNEA_DECK_REGISTRATION="open")
        david = self.confirmed_admin()
        bob = self.post("register", {"name": "bob", "password": PASSWORD, "email": "bob@example.org", "lang": "fr"})[2]
        self.assertEqual(self.get(bob)["account"]["mail"], True)
        text = self.mail.next()[2]
        self.assertIn("Le compte bob est prêt.", text)
        # The same answer in every case, and nothing is sent to an unconfirmed address or an administrator
        answers = [self.post("forgot", {"name": name})[:2] for name in ("bob", "david", "nobody", "NO body")]
        self.assertEqual(answers, [(200, {"ok": True})] * 4)
        self.quiet()
        self.post("confirm", {"code": self.code(text, "mail")})
        by_hand = self.post("link", {"name": "bob"}, david)[1]["code"]
        self.post("forgot", {"name": " Bob ", "lang": "en"})
        recipient, subject, text = self.mail.next()
        self.assertEqual((recipient, subject), ("bob@example.org", "Choose a new Apnea Deck password"))
        code = self.code(text, "code")
        self.assertEqual(self.post("reset", {"code": by_hand, "password": PASSWORD})[0], 200, "Both links work")
        self.assertEqual(self.post("reset", {"code": code, "password": PASSWORD})[0], 403, "A new password cancels the other link")
        self.post("forgot", {"name": "bob"})
        code = self.code(self.mail.next()[2], "code")
        self.assertEqual(self.post("reset", {"code": code, "password": "another password"})[0], 200)
        self.assertEqual(self.post("reset", {"code": code, "password": PASSWORD})[0], 403)
        self.post("forgot", {"name": "bob"})
        code = self.code(self.mail.next()[2], "code")
        self.change("UPDATE emails SET reset_until=?", int(time.time()) - 1)
        self.assertEqual(self.post("reset", {"code": code, "password": PASSWORD})[0], 403, "Too late")
        for _ in range(4):
            self.post("forgot", {"name": "bob"})
        codes = [self.code(self.mail.next()[2], "code") for _ in range(2)]
        self.quiet()  # Five in an hour
        self.assertEqual(self.post("reset", {"code": codes[1], "password": PASSWORD})[0], 200, "The last one still works")

    def progress(self, cookie):
        deadline = time.monotonic() + 15
        while True:
            state = self.get(cookie, "/api/messages")
            if state["sent"] + state["failed"] == state["total"]:
                return state
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def test_messages_of_the_administrator(self):
        self.restart(**self.settings, APNEA_DECK_REGISTRATION="open")
        david = self.confirmed_admin()
        cookies = {}
        for name, lang in (("bob", "en"), ("carol", "fr"), ("eve", "fr"), ("fred", "fr"), ("gina", "fr")):
            body = {"name": name, "password": PASSWORD, "email": name + "@example.org", "lang": lang}
            cookies[name] = self.post("register", body)[2]
            if name == "fred":
                self.mail.next()  # Never confirmed
            else:
                self.confirm()
        accept = lambda name, accepted=True: self.post("messages", {"accepted": accepted}, cookies[name])[0]
        self.assertFalse(self.get(cookies["bob"], "/api/email")["messages"], "Off until the person agrees")
        names = ["david", "nobody", *cookies]
        order = {"names": names, "subject": "Pool closed {0}", "text": "No session é {1}\nSee you"}
        self.assertEqual(self.post("write", order, david)[0], 404, "Nobody agreed")
        for name in ("bob", "carol", "fred", "gina"):
            self.assertEqual(accept(name), 200)
        self.assertEqual(self.post("messages", {"accepted": "yes"}, cookies["bob"])[0], 400)
        self.assertEqual(self.post("messages", {"accepted": True})[0], 401)
        self.post("deactivate", {"name": "gina"}, david)
        self.assertEqual([a["name"] for a in self.get(david, "/api/accounts") if a["messages"]], ["bob", "carol"])
        for cookie, status in ((None, 401), (cookies["bob"], 403)):
            self.assertEqual(self.post("write", order, cookie)[0], status)
        self.assertEqual(self.get(cookies["bob"], "/api/messages"), 403)
        for bad in ({"subject": "a\nBcc: x@example.org"}, {"subject": "a\u2028b"}, {"subject": " "}, {"subject": "a" * 121}, {"text": ""},
                    {"text": "\x00"}, {"text": "\ud800"}, {"text": "a" * 5001}, {"names": "bob"}, {"names": [["bob"]]}):
            self.assertEqual(self.post("write", {**order, **bad}, david)[0], 400, bad)
        self.quiet()

        self.assertEqual(self.post("write", order, david)[1]["total"], 2)
        # The fake server checks that each e-mail shows one recipient only
        received = [self.mail.next() for _ in range(2)]
        self.assertEqual([(r[0], r[1]) for r in received], [("bob@example.org", "Pool closed {0}"), ("carol@example.org", "Pool closed {0}")])
        self.assertTrue(received[0][2].startswith("No session é {1}\nSee you\n"))
        self.assertIn("You receive this message because", received[0][2], "In the language of the person")
        self.assertIn("Vous recevez ce message car", received[1][2])
        self.assertEqual(self.progress(david), {"total": 2, "sent": 2, "failed": 0})
        self.assertEqual(self.post("write", {**order, "names": ["carol"]}, david)[1]["total"], 1)
        self.assertEqual(self.mail.next()[0], "carol@example.org")
        self.progress(david)
        accept("carol", False)
        self.assertEqual(self.post("write", {**order, "names": ["carol"]}, david)[0], 404)
        self.post("email", {"email": ""}, cookies["bob"])
        self.assertEqual(self.post("write", order, david)[0], 404)
        self.assertEqual(accept("bob"), 404, "No address any more")

        # A slow server: account e-mails do not wait, and only one message at a time
        accept("carol"), accept("eve")
        self.mail.delay = 1
        self.assertEqual(self.post("write", order, david)[1]["total"], 2)
        self.assertEqual(self.post("write", order, david)[0], 409)
        self.post("forgot", {"name": "carol", "lang": "fr"})
        first = [self.mail.next()[1] for _ in range(3)]
        self.assertIn("Choisir un nouveau mot de passe Apnea Deck", first[:2])
        self.mail.delay = 0
        self.progress(david)
        # A broken one
        self.mail.secret = "changed"
        for _ in range(7):
            self.assertEqual(self.post("write", order, david)[0], 200)
            self.assertEqual(self.progress(david), {"total": 2, "sent": 0, "failed": 2})
        self.assertFalse(self.get(david, "/api/email")["failed"], "About the account e-mails only")
        self.assertEqual(self.post("write", order, david)[0], 429, "Ten a day")

    def test_change_and_delete_the_address(self):
        david = self.confirmed_admin()
        new = {"email": "new@example.org", "current": PASSWORD}
        self.assertEqual(self.post("email", {**new, "current": "wrong"}, david)[0], 403)
        self.assertEqual(self.post("email", new)[0], 401)
        for bad in ("x", "a@b", "a@example.org\nBcc: b@example.org", "a@example.org,b@example.org", "é@example.org", 3, None):
            self.assertEqual(self.post("email", {**new, "email": bad}, david)[0], 422, bad)
        self.assertEqual(self.post("email", new, david)[0], 200)
        old = self.code(self.mail.next()[2], "mail")
        state = {"enabled": True, "address": "david@example.org", "pending": "new@example.org", "messages": False, "failed": False}
        self.assertEqual(self.get(david, "/api/email"), state, "The old address stays until the new one is confirmed")
        self.assertEqual(self.post("resend", {}, david)[0], 200)
        self.assertEqual(self.post("confirm", {"code": old})[0], 403, "Replaced by the next link")
        self.confirm()
        self.assertEqual(self.get(david, "/api/accounts")[0]["email"], "new@example.org")
        self.assertEqual(self.post("testmail", {}, david)[1]["address"], "new@example.org")
        self.assertEqual(self.mail.next()[1], "Apnea Deck test e-mail")
        for _ in range(2):
            self.assertEqual(self.post("email", new, david)[0], 200)
            code = self.code(self.mail.next()[2], "mail")
        self.assertEqual(self.post("email", new, david)[0], 429, "Five confirmations a day")
        self.change("UPDATE emails SET confirm_until=?", int(time.time()) - 1)
        self.assertEqual(self.post("confirm", {"code": code})[0], 403, "Too late")
        self.assertEqual(self.post("email", {"email": ""}, david)[0], 200)
        self.assertIsNone(self.get(david, "/api/email")["address"])
        self.assertEqual(self.post("testmail", {}, david)[0], 404)

    def test_account_created_by_the_administrator(self):
        david = self.admin()
        answer = self.post("create", {"name": "bob", "email": "bob@example.org", "lang": "fr"}, david)[1]
        self.assertEqual(answer, {"sent": "bob@example.org"}, "The link is not given to the administrator")
        text = self.mail.next()[2]
        self.assertIn("L'administrateur a créé le compte bob pour vous.", text)
        self.assertIs(self.get(david, "/api/accounts")[0]["confirmed"], False)
        bob = self.post("reset", {"code": self.code(text, "code"), "password": PASSWORD})[2]
        self.assertEqual(self.get(bob, "/api/email"), {"enabled": True, "address": "bob@example.org", "pending": None, "messages": False})
        self.assertEqual(self.get(bob, "/api/accounts"), 403)
        self.assertEqual(self.post("testmail", {}, bob)[0], 403)
        self.assertEqual(self.put(bob, {"id": "a", "titre": "Public", "public": True}), 200)
        for cookie in ("", david):
            self.assertNotIn("example.org", str(self.get(cookie, "/api/public")))
        self.assertNotIn("example.org", str(self.get(bob)))
        self.assertIn("code", self.post("create", {"name": "carol"}, david)[1])
        # Without the mail server, an address can still be deleted
        self.restart(APNEA_DECK_ACCOUNTS="1")
        self.assertTrue(self.get(bob)["account"]["mail"])
        self.assertEqual(self.post("email", {"email": ""}, bob)[0], 200)
        self.assertFalse(self.get(bob)["account"]["mail"])
        self.assertEqual(self.post("forgot", {"name": "bob"}, bob)[0], 403)

    def test_broken_server(self):
        david = self.confirmed_admin()
        self.mail.secret = "changed"
        self.assertEqual(self.post("testmail", {}, david)[0], 502)
        self.assertTrue(self.get(david, "/api/email")["failed"])
        self.mail.secret = SECRET
        self.assertEqual(self.post("testmail", {}, david)[0], 200)
        self.assertFalse(self.get(david, "/api/email")["failed"])
        self.mail.next()
        self.mail.delay = 3
        start = time.monotonic()
        self.assertEqual(self.post("create", {"name": "bob", "email": "bob@example.org"}, david)[0], 200)
        self.assertLess(time.monotonic() - start, 2, "The app does not wait for the mail server")
        self.assertEqual(self.mail.next()[0], "bob@example.org")
        self.mail.delay = 0
        # A certificate that is not trusted, and a server that is down: the app starts and answers
        for wrong in ({"SSL_CERT_FILE": "/dev/null"}, {"APNEA_DECK_SMTP_PORT": "1"}):
            self.restart(**{**self.settings, **wrong})
            self.assertEqual(self.post("testmail", {}, david)[0], 502, wrong)
            self.assertIn("code", self.post("link", {"name": "bob"}, david)[1])
        self.assertEqual(self.mail.received, [])

    def test_the_log_has_no_address(self):
        david = self.confirmed_admin()
        self.process.kill()
        self.process.wait()
        env = {**self.env, "APNEA_DECK_SMTP_PORT": "1"}
        process = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        process.stdout.readline()
        self.post("create", {"name": "bob", "email": "bob@example.org"}, david)
        self.post("testmail", {}, david)
        line = process.stdout.readline().decode()
        process.kill()
        self.assertEqual(line, "E-mail not sent: ConnectionRefusedError\n")
        process.stdout.close()

    def test_incomplete_settings(self):
        self.process.kill()
        for change in (
            {"APNEA_DECK_URL": ""}, {"APNEA_DECK_URL": "apnea.example.org"}, {"APNEA_DECK_SMTP_FROM": ""},
            {"APNEA_DECK_SMTP_PORT": "x"}, {"APNEA_DECK_SMTP_SECURITY": "none"}, {"APNEA_DECK_SMTP_PASSWORD": ""},
            {"APNEA_DECK_SMTP_HOST": ""}, {"APNEA_DECK_ACCOUNTS": "0"},
        ):
            done = subprocess.run([sys.executable, "-B", str(SERVER)], env={**self.env, **change}, capture_output=True, text=True, timeout=10)
            self.assertEqual(done.returncode, 1, change)
            self.assertIn("APNEA_DECK_", done.stderr)
            self.assertNotIn(SECRET, done.stderr)


class TextsTest(unittest.TestCase):
    def test_both_languages(self):
        sys.path.insert(0, str(SERVER.parent))
        import mailer
        for kind, languages in mailer.TEXTS.items():
            self.assertEqual(set(languages), {"fr", "en"}, kind)
            french, english = (re.findall(r"\{.\}", languages[lang][1]) for lang in ("fr", "en"))
            self.assertEqual(french, english, kind)
            self.assertEqual(french, [] if kind == "test" else ["{0}", "{1}"], kind)


class ImplicitTlsTest(MailTest):
    implicit = True
    # The rest does not depend on the kind of encryption
    for name in [n for n in dir(MailTest) if n.startswith("test_") and n != "test_account_created_by_the_administrator"]:
        locals()[name] = None
    del name


if __name__ == "__main__":
    unittest.main()
