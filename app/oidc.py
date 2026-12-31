"""Sign-in with an OpenID Connect provider. Standard library only. Off unless an issuer is set."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request

from mailer import URL, setting

ISSUER = setting("OIDC_ISSUER")
CLIENT, SECRET = setting("OIDC_CLIENT_ID"), setting("OIDC_CLIENT_SECRET")
NAME = setting("OIDC_NAME") or "SSO"
ENABLED = bool(ISSUER)
RETURN = URL + "/oidc/callback"
# How the provider is written in the database: a final slash makes no difference
PROVIDER = ISSUER.rstrip("/")
COOKIE = "apnea_deck_oidc"
# A sign-in must be finished within this time. The cookie that ties it to a browser lasts as long.
MINUTES_10 = 600
TIMEOUT, LARGEST, LEEWAY = 10, 1_000_000, 60
MOST = 1000
lock = threading.Lock()
# Sign-ins sent to the provider, by "state", and people who still have to choose a nickname, by browser
started, arrivals = {}, {}
found = {"until": 0, "settings": None}


class Failed(Exception):
    """The provider did not confirm who this is. The message never contains anything received."""


def check_settings(accounts):
    """What is wrong with the settings, or None."""
    if not ENABLED:
        others = [n for n in ("OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_NAME") if setting(n)]
        return f"APNEA_DECK_{others[0]} is set, but APNEA_DECK_OIDC_ISSUER is not." if others else None
    if not accounts:
        return "OIDC needs accounts. Set APNEA_DECK_ACCOUNTS=1, or remove APNEA_DECK_OIDC_ISSUER."
    if not re.fullmatch(r"(https://[^\s/?#@]+|http://localhost(:[0-9]+)?)(/[^\s?#]*)?", URL):
        return "APNEA_DECK_URL must be the public address of the app, such as https://apnea.example.org."
    if not re.fullmatch(r"https://[^\s/?#@]+(/[^\s?#]*)?", ISSUER):
        return "APNEA_DECK_OIDC_ISSUER must be the https address of the provider."
    for name, value in (("CLIENT_ID", CLIENT), ("CLIENT_SECRET", SECRET)):
        if not value:
            return f"APNEA_DECK_OIDC_{name} is missing."
    if len(NAME) > 40 or not NAME.isprintable():
        return "APNEA_DECK_OIDC_NAME must be a short name."
    return None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirection could send the client secret somewhere else."""

    def redirect_request(self, *_):
        return None


def fetch(url, form=None, headers=None):
    """Read a JSON object from the provider. The certificate is always verified."""
    data = urllib.parse.urlencode(form).encode() if form else None
    request = urllib.request.Request(url, data, {"Accept": "application/json", "User-Agent": "Apnea Deck", **(headers or {})})
    with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as answer:
        body = answer.read(LARGEST + 1)
    result = json.loads(body) if len(body) <= LARGEST else None
    if not isinstance(result, dict):
        raise Failed("unexpected answer")
    return result


def discover():
    """The addresses of the provider, read again every hour."""
    if found["until"] > time.monotonic():
        return found["settings"]
    settings = fetch(PROVIDER + "/.well-known/openid-configuration")
    if str(settings.get("issuer")).rstrip("/") != PROVIDER:
        raise Failed("the provider has another issuer")
    for name in ("authorization_endpoint", "token_endpoint"):
        if not str(settings.get(name)).startswith("https://"):
            raise Failed("an address of the provider is not https")
    found.update(settings=settings, until=time.monotonic() + 3600)
    return settings


def keep(store, key, value):
    now = time.monotonic()
    with lock:
        for old in [k for k, (until, _) in store.items() if until < now]:
            del store[old]
        while len(store) >= MOST:
            del store[next(iter(store))]
        store[key] = (now + MINUTES_10, value)


def take(store, key):
    """What was kept under this key, once, or None."""
    with lock:
        until, value = store.pop(key, (0, None))
    return value if until > time.monotonic() else None


def start(account=None):
    """Where to send the browser, and the cookie that ties this sign-in to it.
    "account" is the one to link, or None to sign in."""
    settings = discover()
    state, browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    keep(started, state, {"browser": browser, "nonce": nonce, "verifier": verifier, "account": account})
    address = settings["authorization_endpoint"]
    # No e-mail and no name: only the identifier is asked for
    return address + ("&" if "?" in address else "?") + urllib.parse.urlencode({
        "response_type": "code", "client_id": CLIENT, "redirect_uri": RETURN, "scope": "openid",
        "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256",
    }), browser


def finish(query, browser):
    """Check the return from the provider. Returns the account to link, or None, and the identifier of the person."""
    values = {k: v[0] for k, v in urllib.parse.parse_qs(query).items() if len(v) == 1}
    begun = take(started, values.get("state", ""))
    if not begun or not hmac.compare_digest(begun["browser"], browser):
        raise Failed("unknown or late return")
    if "error" in values or not values.get("code"):
        raise Failed("refused by the provider")
    settings = discover()
    if values.get("iss", settings["issuer"]) != settings["issuer"]:
        raise Failed("return from another provider")
    form = {"grant_type": "authorization_code", "code": values["code"], "redirect_uri": RETURN, "code_verifier": begun["verifier"]}
    headers = {}
    methods = settings.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
    if "client_secret_basic" in methods:
        pair = f"{urllib.parse.quote_plus(CLIENT)}:{urllib.parse.quote_plus(SECRET)}"
        headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
    else:
        form.update(client_id=CLIENT, client_secret=SECRET)
    token = fetch(settings["token_endpoint"], form, headers).get("id_token")
    return begun["account"], identify(token, settings["issuer"], begun["nonce"])


def identify(token, issuer, nonce):
    """The identifier in an ID token. It comes straight from the provider over verified HTTPS, which OpenID Connect
    Core 3.1.3.7 accepts in place of checking its signature. Never call this with a token received any other way."""
    try:
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        audience = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        good = (
            token.count(".") == 2 and claims["iss"] == issuer and CLIENT in audience
            and claims.get("azp", CLIENT if len(audience) == 1 else None) == CLIENT
            and claims["exp"] > time.time() - LEEWAY and claims["iat"] < time.time() + LEEWAY
            and hmac.compare_digest(claims["nonce"], nonce)
        )
        subject = claims["sub"]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        raise Failed("unreadable identity") from None
    if not good or not isinstance(subject, str) or not 0 < len(subject) <= 255:
        raise Failed("identity refused")
    return subject
