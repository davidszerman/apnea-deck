"""A small SMTP server that keeps what it receives, for the tests. It speaks STARTTLS and AUTH PLAIN."""
import base64
import email
import email.policy
import re
import socketserver
import ssl
import subprocess
import threading
import time
from pathlib import Path

USER, SECRET = "sender", "smtp secret"


def certificate(folder):
    """A certificate for localhost, and the TLS context of a server that uses it."""
    folder = Path(folder)
    path = folder / "certificate.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost",
         "-addext", "subjectAltName=DNS:localhost", "-keyout", folder / "key.pem", "-out", path],
        check=True, capture_output=True)
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(path, folder / "key.pem")
    return path, context


class Session(socketserver.StreamRequestHandler):
    def say(self, line):
        self.wfile.write(line.encode() + b"\r\n")
        self.wfile.flush()

    def encrypt(self):
        self.connection = self.server.context.wrap_socket(self.connection, server_side=True)
        self.rfile, self.wfile = self.connection.makefile("rb"), self.connection.makefile("wb")

    def handle(self):
        mail, secure, signed_in = self.server, self.server.implicit, False
        try:
            if secure:
                self.encrypt()
            time.sleep(mail.delay)
            self.say("220 test")
            while line := self.rfile.readline().decode().strip():
                word = line.split()[0].upper()
                if word == "EHLO":
                    self.say("250-test")
                    self.say("250 AUTH PLAIN" if secure else "250 STARTTLS")
                elif word == "STARTTLS":
                    self.say("220 go")
                    self.encrypt()
                    secure = True
                elif word == "AUTH":
                    signed_in = base64.b64decode(line.split()[2]).decode().split("\0")[1:] == [USER, mail.secret]
                    self.say("235 ok" if signed_in else "535 no")
                elif word == "RCPT":
                    recipient = re.search(r"<(.*)>", line)[1]
                    self.say("250 ok" if signed_in else "530 no")
                elif word == "DATA":
                    self.say("354 go")
                    lines = []
                    while (data := self.rfile.readline()) != b".\r\n":
                        lines.append(data[1:] if data.startswith(b".") else data)
                    message = email.message_from_bytes(b"".join(lines), policy=email.policy.default)
                    mail.received.append((recipient, message))
                    self.say("250 ok")
                elif word == "QUIT":
                    return self.say("221 bye")
                else:
                    self.say("250 ok")
        except OSError:
            pass  # The app hung up
        finally:
            self.connection.close()


class FakeSmtp(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, folder, implicit=False):
        self.certificate, self.context = certificate(folder)
        self.implicit, self.delay, self.secret, self.received = implicit, 0, SECRET, []
        super().__init__(("127.0.0.1", 0), Session)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def settings(self, url):
        return {
            "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_URL": url, "APNEA_DECK_SMTP_HOST": "localhost",
            "APNEA_DECK_SMTP_PORT": str(self.server_address[1]), "APNEA_DECK_SMTP_USER": USER,
            "APNEA_DECK_SMTP_PASSWORD": SECRET, "APNEA_DECK_SMTP_FROM": "app@example.org",
            "APNEA_DECK_SMTP_SECURITY": "tls" if self.implicit else "starttls", "SSL_CERT_FILE": str(self.certificate),
        }

    def next(self):
        """The oldest message that has not been read: recipient, subject, text."""
        deadline = time.monotonic() + 15
        while not self.received:
            assert time.monotonic() < deadline, "No e-mail arrived"
            time.sleep(0.02)
        recipient, message = self.received.pop(0)
        assert message["To"] == recipient, "One recipient only"
        return recipient, message["Subject"], message.get_content().replace("\r\n", "\n")
