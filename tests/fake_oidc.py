"""A small OpenID Connect provider for the tests. It signs in "person" without asking anything."""
import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fake_smtp import certificate

CLIENT, SECRET = "apnea-deck", "client secret:é"


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, body, status=200, location=None):
        body = json.dumps(body).encode()
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        provider, url = self.server, urllib.parse.urlsplit(self.path)
        if url.path == "/app/.well-known/openid-configuration":
            return self.reply({
                "issuer": provider.issuer, "authorization_endpoint": provider.address + "/authorize",
                "token_endpoint": provider.address + "/token", "token_endpoint_auth_methods_supported": [provider.method],
            })
        if url.path != "/authorize":
            return self.reply({}, 404)
        asked = dict(urllib.parse.parse_qsl(url.query))
        provider.asked.append(asked)
        back = {"state": asked["state"], "iss": provider.issuer}
        if provider.person:
            back["code"] = secrets.token_urlsafe(8)
            provider.codes[back["code"]] = (provider.person, asked)
        else:
            back["error"] = "access_denied"
        self.reply({}, 302, asked["redirect_uri"] + "?" + urllib.parse.urlencode(back))

    def do_POST(self):
        provider = self.server
        form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        if provider.redirect_token:
            return self.reply({}, 302, provider.address + "/elsewhere")
        if provider.method == "client_secret_basic":
            pair = base64.b64decode(self.headers["Authorization"].split()[1]).decode().split(":")
            client, secret = map(urllib.parse.unquote_plus, pair)
        else:
            client, secret = form.get("client_id"), form.get("client_secret")
        person, asked = provider.codes.pop(form["code"], (None, None))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
        if (client, secret) != (CLIENT, SECRET) or not person or challenge != asked["code_challenge"] or form["redirect_uri"] != asked["redirect_uri"]:
            return self.reply({"error": "invalid_grant"}, 400)
        now = int(time.time())
        claims = {"iss": provider.issuer, "aud": CLIENT, "sub": person, "nonce": asked["nonce"], "iat": now, "exp": now + 300,
                  "email": "private@example.org", **provider.change}
        parts = [base64.urlsafe_b64encode(json.dumps(part).encode()).decode().rstrip("=") for part in ({"alg": "RS256"}, claims)]
        self.reply({"access_token": "access", "token_type": "Bearer", "id_token": ".".join([*parts, "signature"])})


class FakeProvider(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, folder):
        self.certificate, context = certificate(folder)
        super().__init__(("127.0.0.1", 0), Provider)
        self.socket = context.wrap_socket(self.socket, server_side=True)
        self.address = f"https://localhost:{self.server_address[1]}"
        self.issuer = self.address + "/app/"
        self.person, self.method, self.change, self.redirect_token = "person-1", "client_secret_basic", {}, False
        self.codes, self.asked = {}, []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, *_):
        pass  # The app refused the certificate

    def settings(self, url):
        return {
            "APNEA_DECK_ACCOUNTS": "1", "APNEA_DECK_URL": url, "APNEA_DECK_OIDC_ISSUER": self.issuer,
            "APNEA_DECK_OIDC_CLIENT_ID": CLIENT, "APNEA_DECK_OIDC_CLIENT_SECRET": SECRET, "APNEA_DECK_OIDC_NAME": "Authentik",
            "SSL_CERT_FILE": str(self.certificate), "NO_PROXY": "localhost", "no_proxy": "localhost",
        }
