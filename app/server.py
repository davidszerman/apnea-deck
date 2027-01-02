"""Apnea Deck server: serves the page and stores sessions. Standard library and SQLite only."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import unicodedata
import urllib.parse
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import changes
import mailer
import mcp
import oidc
import sharing
from sharing import Refused

STATIC = Path(__file__).resolve().parent / "static"
DATABASE = Path(os.environ.get("APNEA_DECK_DATA", "/data")) / "apnea-deck.db"
# Written in the image when it is built from a tag. It goes in the page, so only expected characters are kept.
VERSION = re.sub(r"[^\w.-]", "", os.environ.get("APNEA_DECK_VERSION", ""))[:40]
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    # Made from icon.svg: the iPhone and some Android launchers need images. "maskable" leaves a margin for a round icon.
    **{f"/{name}.png": (f"{name}.png", "image/png") for name in ("apple-touch-icon", "icon-192", "icon-512", "icon-maskable-512")},
}
# Kinds of items the page may store: sessions, exercise library, debriefs, session templates, training cycles,
# one item with the favourite and recent exercises, and cycle templates, which hold their sessions
KINDS = ("seances", "biblio", "bilans", "modeles", "cycles", "reperes", "cyclesmodeles")
# Kinds that can be shared with everyone
TEMPLATE_KINDS = ("modeles", "biblio", "cyclesmodeles")
# Kinds whose uses are counted
COUNTED_KINDS = ("modeles", "biblio")
# Goals of a level and their highest value: metres, seconds, or a number of breath-holds.
# "puis" is the distance swum right after the static breath-hold, and "puisT" its time.
GOALS = {"dist": 1000, "n": 50, "m": 1000, "inter": 3600, "stat": 3600, "puis": 1000, "puisT": 3600, "prof": 300}
MAX_LEVELS = 30
# A provided exercise changed by the administrator
EXERCISE_BYTES, EXERCISE_LINES, EXERCISE_LINE = 20_000, 100, 1000
SESSION_TEMPLATE_BYTES = 200_000
PROVIDED_ID = re.compile(r"(type|modele|cycle)-[0-9]{1,3}")
# Training theme of an exercise. Empty: none, even if the provided one has a theme.
THEMES = ("", "technique", "hypercapnie", "relaxation")
DISCIPLINES = ("statique", "dynamique", "deux")
# Every empty session starts with this exercise and its safety instructions, so it cannot be deleted
INTRODUCTION = "type-1"
# Longest text under the goals
GOALS_TEXT = 200
# Below this number, the use count of shared content is only given to who manages it: on a small server, "1" could tell who used it
FEW_USES = 5
# Link from a copy to what it was made from: "m" for one's own content, "c" for what is shared with everyone
LINK = re.compile(r"([mc])/(biblio|modeles)/([a-z0-9-]{1,40})")
# An account cannot fill the disk with invented copies: past this number, they are stored but no longer counted
MAX_COUNTED, COUNTED_STEPS = 20_000, 200
MAX_BYTES, MAX_ITEMS, REVISIONS = 200_000, 3000, 20
# Fields of the safety page of the printed sheet. Only the last two can be empty.
SHEET_FIELDS, SHEET_OPTIONAL, SHEET_TEXT = ("prerequis", "avant", "pendant", "sortie", "probleme", "aCote", "notes"), ("aCote", "notes"), 1000
# Space-separated origins allowed to embed the app, for example a dashboard
FRAME_ANCESTORS = " ".join(["'self'", *os.environ.get("APNEA_DECK_FRAME_ANCESTORS", "").split()])
CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors "
)
# Accounts are optional. Without them, everything belongs to SHARED and anyone can read and edit it.
ACCOUNTS = os.environ.get("APNEA_DECK_ACCOUNTS", "").strip().lower() in ("1", "true", "yes", "on")
SHARED = 0
# The optional connector for Claude. A wrong setting leaves it off, and the app works as usual.
CLAUDE = mcp.asked() and not mcp.problem(ACCOUNTS)
# Claude may send a whole cycle at once
MCP_BYTES, FORM_BYTES = 500_000, 20_000
# With accounts, owner of the exercises and templates shared with everyone: they belong to no account
COMMON = -1
# Who can create an account: "open" anyone, "approval" anyone but the administrator activates it,
# "closed" only the administrator
REGISTRATION = os.environ.get("APNEA_DECK_REGISTRATION", "").strip().lower() or "approval"
# Anyone can register, so an ordinary account cannot fill the disk
MAX_ACCOUNTS, ACCOUNT_ITEMS, ACCOUNT_BYTES = 200, 500, 20_000_000
REGISTRATIONS_PER_HOUR = 20
# Names of a person, and messages of the administrator
NAME_LENGTH, SUBJECT_LENGTH, MESSAGE_LENGTH = 40, 120, 5000
FAILURES, FAILURE_WINDOW = 5, 300
DAY = 86400
SESSION_DAYS, RESET_DAYS = 180, 1
# A forgotten password link sent by e-mail is shorter than the one given by the administrator
MAILED_RESET = 3600
COOKIE = "apnea_deck"
SIGN_IN = {"error": "Sign in", "accounts": True, "registration": REGISTRATION, "mail": mailer.ENABLED,
           "oidc": oidc.NAME if oidc.ENABLED else None}
# A phone keeps the list of public sessions, so its size is limited. The most recent come first.
PUBLIC_ITEMS, PUBLIC_BYTES = 300, 600_000
DELETED_ITEMS, DELETED_BYTES, GONE_BYTES = 100, 2_000_000, 200_000
# Student displays: what another screen shows during a session. In memory only, never in the database.
# After DISPLAY_SECONDS without news from the phone, a display is erased. "owner" is an account, or None for everyone without one.
DISPLAY_SECONDS, DISPLAY_BYTES, DISPLAY_LINES = 600, 20_000, 100
DISPLAYS_ACCOUNT, DISPLAYS_OTHERS = 3, 20
displays, displays_lock = {}, threading.Lock()
write_lock = threading.Lock()
hash_lock = threading.Lock()
attempts_lock = threading.Lock()
failures, registrations = {}, []


@contextmanager
def database():
    connection = sqlite3.connect(DATABASE, timeout=10)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def prepare_database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
CREATE TABLE IF NOT EXISTS items(
  n INTEGER PRIMARY KEY, kind TEXT NOT NULL, id TEXT NOT NULL,
  content TEXT, updated TEXT NOT NULL, owner INTEGER NOT NULL DEFAULT 0, UNIQUE(owner, kind, id));
-- Previous versions, to recover from a mistake or a deletion
CREATE TABLE IF NOT EXISTS revisions(
  n INTEGER PRIMARY KEY, item INTEGER NOT NULL, content TEXT, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS revisions_item ON revisions(item);
CREATE TABLE IF NOT EXISTS accounts(
  n INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, password TEXT, admin INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL, reset TEXT, reset_until INTEGER);
-- Only a fingerprint of each token is stored
CREATE TABLE IF NOT EXISTS logins(token TEXT PRIMARY KEY, account INTEGER NOT NULL, until INTEGER NOT NULL);
-- Optional e-mail addresses. "pending" becomes "address" once the link sent to it has been opened.
-- "confirm" and "reset" are fingerprints of the links that were sent.
CREATE TABLE IF NOT EXISTS emails(
  account INTEGER PRIMARY KEY, address TEXT, pending TEXT, lang TEXT NOT NULL,
  confirm TEXT, confirm_until INTEGER, reset TEXT, reset_until INTEGER);
-- Templates provided by the page that the administrator has hidden
CREATE TABLE IF NOT EXISTS hidden_templates(id TEXT PRIMARY KEY);
-- Provided exercises that the administrator has changed or deleted. Without content, the exercise of the page is used.
CREATE TABLE IF NOT EXISTS provided_exercises(id TEXT PRIMARY KEY, content TEXT, deleted INTEGER NOT NULL DEFAULT 0);
-- The same for the provided session templates
CREATE TABLE IF NOT EXISTS provided_sessions(id TEXT PRIMARY KEY, content TEXT, deleted INTEGER NOT NULL DEFAULT 0);
-- Goals of the levels that the administrator has changed or added. The others are in the page.
CREATE TABLE IF NOT EXISTS levels(code TEXT PRIMARY KEY, content TEXT NOT NULL);
-- Default texts of the safety page that the administrator has changed. The others are in the page.
CREATE TABLE IF NOT EXISTS sheet_texts(language TEXT PRIMARY KEY, content TEXT NOT NULL);
-- Default text under the goals that the administrator has changed, empty or not. The provided one is in the page.
CREATE TABLE IF NOT EXISTS goals_texts(language TEXT PRIMARY KEY, content TEXT NOT NULL);
-- Accounts linked to an identity provider: its address and its technical identifier, nothing else
CREATE TABLE IF NOT EXISTS identities(
  account INTEGER PRIMARY KEY, issuer TEXT NOT NULL, subject TEXT NOT NULL, UNIQUE(issuer, subject));
-- How many times each exercise and template was used: a total and the month of the last use, never who nor where.
-- "since" is the day it was added, or NULL if it is older than this table. The row without a kind gives the day the count started.
CREATE TABLE IF NOT EXISTS uses(
  owner INTEGER NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL, since TEXT, total INTEGER NOT NULL DEFAULT 0, last TEXT,
  PRIMARY KEY(owner, kind, id)) WITHOUT ROWID;
-- Identifiers of the copies already counted, so that each one counts once. What they were made from is not kept here.
CREATE TABLE IF NOT EXISTS counted(
  owner INTEGER NOT NULL, copy TEXT NOT NULL, PRIMARY KEY(owner, copy)) WITHOUT ROWID;""" + mcp.TABLES + changes.TABLES + sharing.TABLES)
        changes.erase_old(db)
        db.execute("INSERT OR IGNORE INTO uses(owner, kind, id, since) VALUES(?,'','',?)", (SHARED, today()))
        if "owner" not in [column[1] for column in db.execute("PRAGMA table_info(items)")]:
            # Database from before accounts: SQLite cannot change a UNIQUE rule, so the table is rebuilt
            db.executescript("""
BEGIN IMMEDIATE;
CREATE TABLE items_new(
  n INTEGER PRIMARY KEY, kind TEXT NOT NULL, id TEXT NOT NULL,
  content TEXT, updated TEXT NOT NULL, owner INTEGER NOT NULL DEFAULT 0, UNIQUE(owner, kind, id));
INSERT INTO items_new(n, kind, id, content, updated) SELECT n, kind, id, content, updated FROM items;
DROP TABLE items;
ALTER TABLE items_new RENAME TO items;
COMMIT;""")
        if "public" not in [column[1] for column in db.execute("PRAGMA table_info(items)")]:
            db.execute("ALTER TABLE items ADD COLUMN public INTEGER NOT NULL DEFAULT 0")
            db.execute("ALTER TABLE items ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
        if "disabled" not in [column[1] for column in db.execute("PRAGMA table_info(accounts)")]:
            # A deactivated account also has active=0, so that earlier versions refuse it too
            db.execute("ALTER TABLE accounts ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0")
        if "first" not in [column[1] for column in db.execute("PRAGMA table_info(accounts)")]:
            # Optional names of the person, seen only by them and the administrators
            db.execute("ALTER TABLE accounts ADD COLUMN first TEXT NOT NULL DEFAULT ''")
            db.execute("ALTER TABLE accounts ADD COLUMN last TEXT NOT NULL DEFAULT ''")
        if "messages" not in [column[1] for column in db.execute("PRAGMA table_info(emails)")]:
            # Whether the person agreed to receive the messages of the administrator
            db.execute("ALTER TABLE emails ADD COLUMN messages INTEGER NOT NULL DEFAULT 0")
        if "manager" not in [column[1] for column in db.execute("PRAGMA table_info(accounts)")]:
            # A content manager changes what is shared with everyone, and sees nothing of the accounts
            # The column tells that the move is done: both are written together, or not at all
            move_shared(db)
            db.execute("ALTER TABLE accounts ADD COLUMN manager INTEGER NOT NULL DEFAULT 0")
        db.execute("CREATE INDEX IF NOT EXISTS items_public ON items(updated) WHERE public=1")
        if ACCOUNTS:
            claim_shared(db)
        if not CLAUDE:
            # Turned off: nobody finds the door open again when it is turned on later
            db.execute("DELETE FROM claude_accesses")


def move_shared(db):
    """Once: what administrators share leaves their account, so that others can change it and it stays when they leave.
    What a former administrator had shared is no longer visible: it stays private in their account."""
    rows = db.execute(
        "SELECT i.n, i.owner, i.kind, i.id, i.content, i.updated, a.admin AND a.active FROM items i JOIN accounts a ON a.n=i.owner "
        "WHERE i.kind IN ('modeles','biblio') AND i.public=1 AND i.content IS NOT NULL ORDER BY i.n"
    ).fetchall()
    for n, owner, kind, item_id, content, updated, offered in rows:
        if offered:
            item = common_item(db, kind, json.loads(content))
            db.execute(
                "INSERT INTO items(owner, kind, id, content, updated) VALUES(?,?,?,?,?)", (COMMON, kind, item["id"], compact(item), updated))
            leave_moved(db, n)
        else:
            db.execute("UPDATE items SET public=0 WHERE n=?", (n,))


def erase_daily():
    """The log of the changes is also erased on a server that is never restarted."""
    def work():
        try:
            with write_lock, database() as db:
                changes.erase_old(db)
        except sqlite3.Error as error:
            print(type(error).__name__, file=sys.stderr, flush=True)
        erase_daily()

    timer = threading.Timer(DAY, work)
    timer.daemon = True
    timer.start()


def leave_moved(db, n):
    """The row stays, without content, so that the phones remove the item. public=1 tells it from a deletion, which can be undone."""
    db.execute("INSERT INTO revisions(item, content, updated) SELECT n, content, updated FROM items WHERE n=?", (n,))
    db.execute("UPDATE items SET content=NULL, public=1 WHERE n=?", (n,))


def today():
    return datetime.now(timezone.utc).date().isoformat()


def without_links(item):
    """An item without what it was made from, for other people."""
    item = {k: v for k, v in item.items() if k != "issu"}
    if isinstance(item.get("ex"), list):
        item["ex"] = [without_links(e) if isinstance(e, dict) else e for e in item["ex"]]
    return item


def compact(item):
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"))


def shareable(item):
    item = without_links({k: v for k, v in item.items() if k not in (*PRIVATE_FIELDS, "enc", "commun", "public")})
    if isinstance(item.get("seances"), list):
        # The sessions inside a cycle template
        item["seances"] = [shareable(s) for s in item["seances"] if isinstance(s, dict)]
    return item


def common_item(db, kind, item):
    """A shared copy of an item: without the name of the instructor or its private fields, and with an id that nothing else uses."""
    item = shareable(item)
    taken = db.execute("SELECT 1 FROM items WHERE owner=? AND kind=? AND id=?", (COMMON, kind, item["id"])).fetchone()
    if taken or PROVIDED_ID.fullmatch(item["id"]):
        item["id"] = secrets.token_hex(6)
    return item


def claim_shared(db):
    """Give what was stored without an account to the first administrator."""
    admin = db.execute("SELECT min(n) FROM accounts WHERE admin=1").fetchone()[0]
    if admin is None:
        return
    for n, kind, item_id, content in db.execute(
        "SELECT n, kind, id, content FROM items WHERE owner=?", (SHARED,)
    ).fetchall():
        existing = db.execute(
            "SELECT content FROM items WHERE owner=? AND kind=? AND id=?", (admin, kind, item_id)
        ).fetchone()
        if existing:
            if content is None or existing[0] == content or kind == "reperes":
                continue
            # Both versions are kept
            item_id = secrets.token_hex(6)
            content = json.dumps({**json.loads(content), "id": item_id}, ensure_ascii=False, separators=(",", ":"))
        db.execute("UPDATE items SET owner=?, id=?, content=? WHERE n=?", (admin, item_id, content, n))
    for kind, item_id in db.execute("SELECT kind, id FROM uses WHERE owner=? AND kind!=''", (SHARED,)).fetchall():
        move_uses(db, kind, (SHARED, item_id), (admin, item_id))
    db.execute("INSERT OR IGNORE INTO counted SELECT ?, copy FROM counted WHERE owner=?", (admin, SHARED))
    db.execute("DELETE FROM counted WHERE owner=?", (SHARED,))


def move_uses(db, kind, old, new):
    """The count follows an exercise or a template that changes owner."""
    if kind not in COUNTED_KINDS:
        return
    row = db.execute("SELECT since, total, last FROM uses WHERE owner=? AND kind=? AND id=?", (old[0], kind, old[1])).fetchone()
    db.execute("DELETE FROM uses WHERE owner=? AND kind=? AND id=?", (old[0], kind, old[1]))
    since, total, last = row or (None, 0, None)
    db.execute(
        "INSERT INTO uses(owner, kind, id, since, total, last) VALUES(?,?,?,?,?,?) ON CONFLICT DO UPDATE "
        "SET since=excluded.since, total=total+excluded.total, last=nullif(max(coalesce(last, ''), coalesce(excluded.last, '')), '')",
        (new[0], kind, new[1], since, total, last),
    )


def count_uses(db, owner, links):
    """Count what these copies, (identifier, link) pairs, were made from. A copy that is already known does not count again."""
    links = [(copy, LINK.fullmatch(link)) for copy, link in links[:COUNTED_STEPS]
             if isinstance(copy, str) and isinstance(link, str) and 0 < len(copy) <= 40]
    for copy, link in links:
        if not link or db.execute("SELECT 1 FROM counted WHERE owner=? AND copy=?", (owner, copy)).fetchone():
            continue
        if db.execute("SELECT count(*) FROM counted WHERE owner=?", (owner,)).fetchone()[0] >= MAX_COUNTED:
            return
        scope, kind, item_id = link.groups()
        target = owner if scope == "m" else COMMON
        row = db.execute("SELECT content, public FROM items WHERE owner=? AND kind=? AND id=?", (target, kind, item_id)).fetchone()
        if scope == "m" and row and row[0] is None and row[1]:
            # Moved to the shared content since the copy was made, for example on a phone without a network
            target = COMMON
        elif scope == "c" and not row and not re.fullmatch(("type" if kind == "biblio" else "modele") + "-[0-9]{1,3}", item_id):
            continue
        db.execute("INSERT INTO counted VALUES(?,?)", (owner, copy))
        db.execute(
            "INSERT INTO uses(owner, kind, id, total, last) VALUES(?,?,?,1,?) "
            "ON CONFLICT DO UPDATE SET total=total+1, last=excluded.last", (target, kind, item_id, today()[:7]))


def links_of(kind, item):
    """What an item and its exercises were made from. In a debrief, only the exercises added during the session have a link."""
    if kind == "cyclesmodeles":
        sessions = item.get("seances")
        return [link for s in (sessions if isinstance(sessions, list) else []) if isinstance(s, dict) for link in links_of("modeles", {"ex": s.get("ex")})]
    steps = item.get("et" if kind == "bilans" else "ex")
    return [(x.get("id"), x.get("issu")) for x in [item, *(steps if isinstance(steps, list) else [])] if isinstance(x, dict) and "issu" in x]


def count_draft(db, owner, body):
    """Exercises chosen for a shared template. They are sent beside it, because what is shared keeps no link."""
    links = body.get("uses")
    if isinstance(links, list):
        count_uses(db, owner, links_of("modeles", {"ex": links}))


def read_uses(db, owner, exact=True):
    """Totals of the content of an owner: [total, month of the last use, day it was added]. Small totals are left out if they are not exact."""
    rows = db.execute("SELECT kind, id, total, last, since FROM uses WHERE owner=? AND kind!='' ORDER BY kind, id", (owner,))
    return {f"{kind}/{item_id}": [total if exact or total >= FEW_USES else None, last if exact else None, since]
            for kind, item_id, total, last, since in rows if exact or total >= FEW_USES or since}


def counted_since(db):
    return db.execute("SELECT since FROM uses WHERE owner=? AND kind=''", (SHARED,)).fetchone()[0]


def fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    # One at a time: each needs 16 MB and the container has little memory
    if not hash_lock.acquire(timeout=10):
        raise Refused(429, "Too many attempts")
    try:
        key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5)
    finally:
        hash_lock.release()
    return f"{salt.hex()}:{key.hex()}"


def password_matches(password, stored):
    # An unknown name takes as long as a wrong password
    salt = bytes.fromhex(stored.split(":")[0]) if stored else bytes(16)
    return hmac.compare_digest(hash_password(password, salt), stored or "")


def check_password(name, password, stored):
    """Refuse a wrong password, and slow down whoever tries many of them."""
    now = time.monotonic()
    with attempts_lock:
        for key in [k for k, times in failures.items() if times[-1] < now - FAILURE_WINDOW]:
            del failures[key]
        recent = [t for t in failures.get(name, []) if t > now - FAILURE_WINDOW]
        if len(recent) >= FAILURES:
            raise Refused(429, "Too many attempts")
        # Counted before the check, so that parallel requests are counted too
        failures[name] = [*recent, now]
    if not password_matches(password, stored):
        raise Refused(403, "Wrong name or password")
    with attempts_lock:
        failures.pop(name, None)


def text(body, field, longest=200):
    value = body.get(field)
    if not isinstance(value, str) or not 0 < len(value) <= longest:
        raise ValueError
    return value


def one_line(body, field, longest):
    """A text without line breaks or control characters, which can be empty."""
    value = body.get(field)
    if not isinstance(value, str) or any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in value):
        raise ValueError
    value = " ".join(value.split())
    if len(value) > longest:
        raise ValueError
    return value


def language(body):
    return "fr" if body.get("lang") == "fr" else "en"


def new_address(body):
    """The e-mail address of the request, or None."""
    address = body.get("email")
    if address in (None, "") or not mailer.ENABLED:
        return None
    address = address.strip() if isinstance(address, str) else ""
    if len(address) > 254 or not mailer.ADDRESS.fullmatch(address):
        raise Refused(422, "Check the e-mail address")
    return address


def new_name(name):
    name = name.strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{3,30}", name):
        raise ValueError
    return name


def new_password(body):
    password = text(body, "password")
    if len(password) < 10:
        raise ValueError
    return hash_password(password)


def log_in(db, account):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM logins WHERE until<?", (now,))
    db.execute("INSERT INTO logins VALUES(?,?,?)", (fingerprint(token), account, now + SESSION_DAYS * DAY))
    return token


def reset_code(db, account):
    """A code that lets its holder choose a new password, once."""
    code = secrets.token_urlsafe(24)
    db.execute(
        "UPDATE accounts SET reset=?, reset_until=? WHERE n=?",
        (fingerprint(code), int(time.time()) + RESET_DAYS * DAY, account),
    )
    return code


def set_pending(db, account, address, lang, code):
    """Remember an address until its owner opens the link that contains this code."""
    db.execute(
        "INSERT INTO emails(account, pending, lang, confirm, confirm_until) VALUES(?,?,?,?,?) "
        "ON CONFLICT(account) DO UPDATE SET pending=excluded.pending, lang=excluded.lang, "
        "confirm=excluded.confirm, confirm_until=excluded.confirm_until",
        (account, address, lang, fingerprint(code), int(time.time()) + DAY),
    )


def confirm_pending(db, code):
    """Returns whether this code confirmed an address. Links sent to the previous one stop working."""
    return bool(db.execute(
        "UPDATE emails SET address=pending, pending=NULL, confirm=NULL, confirm_until=NULL, reset=NULL, reset_until=NULL "
        "WHERE confirm=? AND confirm_until>?",
        (code, int(time.time())),
    ).rowcount)


def may_confirm(account, address):
    """Whether one more confirmation can be sent. Its recipient may be a stranger, so there are few."""
    return mailer.allowed((("confirm", account), 5, DAY), (("confirm", address.lower()), 5, DAY))


def add_account(db, name, password=None, admin=False, active=True):
    if db.execute("SELECT 1 FROM accounts WHERE name=?", (name,)).fetchone():
        raise Refused(409, "This name is taken")
    if db.execute("SELECT count(*) FROM accounts").fetchone()[0] >= MAX_ACCOUNTS and not admin:
        raise Refused(507, "Too many accounts")
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return db.execute(
        "INSERT INTO accounts(name, password, admin, active, created) VALUES(?,?,?,?,?)",
        (name, password, admin, active, created),
    ).lastrowid


def register(body):
    """Create an account. Returns its login token, or None if the administrator must activate it first."""
    if REGISTRATION == "closed":
        raise Refused(403, "Only the administrator creates accounts")
    name, address, password = new_name(text(body, "name")), new_address(body), new_password(body)
    return open_account(name, language(body), password=password, address=address)


def open_account(name, lang, password=None, address=None, subject=None):
    """Create the account of someone who registers, with a password or the identifier given by the provider."""
    now, code = time.monotonic(), secrets.token_urlsafe(24)
    with write_lock, database() as db:
        # Until the administrator exists, nobody can take their name
        if not db.execute("SELECT 1 FROM accounts WHERE admin=1").fetchone():
            raise Refused(503, "The administrator account does not exist yet")
        registrations[:] = [t for t in registrations if t > now - 3600]
        if len(registrations) >= REGISTRATIONS_PER_HOUR:
            raise Refused(429, "Too many attempts")
        active = REGISTRATION == "open"
        account = add_account(db, name, password, active=active)
        if subject and not link_identity(db, account, subject):
            raise Refused(403, "This identity already has an account")
        registrations.append(now)
        if address:
            set_pending(db, account, address, lang, code)
        token = log_in(db, account) if active else None
        administrators = db.execute(
            "SELECT e.address, e.lang FROM emails e JOIN accounts a ON a.n=e.account WHERE a.admin=1 AND a.active=1 AND e.address IS NOT NULL"
        ).fetchall()
    if address and may_confirm(account, address):
        mailer.send("ready" if active else "waiting", lang, address, name, "#mail=" + code)
    if mailer.ENABLED and not active:
        for administrator, admin_lang in administrators:
            mailer.send("request", admin_lang, administrator, name)
    return token


def link_identity(db, account, subject):
    """Returns whether the identity now belongs to this account. An account has one at most."""
    owner = db.execute("SELECT account FROM identities WHERE issuer=? AND subject=?", (oidc.PROVIDER, subject)).fetchone()
    if owner:
        return owner[0] == account
    db.execute("INSERT OR REPLACE INTO identities VALUES(?,?,?)", (account, oidc.PROVIDER, subject))
    return True


def unlink_identity(account):
    with write_lock, database() as db:
        if not db.execute("SELECT password FROM accounts WHERE n=?", (account["id"],)).fetchone()[0]:
            raise Refused(409, "This account has no password")
        db.execute("DELETE FROM identities WHERE account=?", (account["id"],))
    return {"ok": True}


def log_oidc(error):
    """Enough to correct the settings. Other details could contain what the provider sent."""
    reason = error if isinstance(error, oidc.Failed) else getattr(error, "reason", "")
    print("OIDC:", type(error).__name__, reason, file=sys.stderr, flush=True)


def oidc_start(account=None):
    try:
        return oidc.start(account and account["id"])
    except Exception as error:
        log_oidc(error)
        raise Refused(502, "The provider does not answer") from None


def oidc_return(query, browser, account):
    """The person is back from the provider. Returns what the page must say, and a login token or None."""
    try:
        to_link, subject = oidc.finish(query, browser)
    except Exception as error:
        log_oidc(error)
        return "failed", None
    with write_lock, database() as db:
        if to_link:
            # Still signed in to the same account
            if not account or account["id"] != to_link:
                return "failed", None
            return "linked" if link_identity(db, to_link, subject) else "taken", None
        found = db.execute(
            "SELECT a.n, a.active, a.disabled FROM accounts a JOIN identities i ON i.account=a.n WHERE i.issuer=? AND i.subject=?",
            (oidc.PROVIDER, subject),
        ).fetchone()
        if found:
            if not found[1]:
                return "off" if found[2] else "waiting", None
            return "", log_in(db, found[0])
    if REGISTRATION == "closed":
        return "none", None
    oidc.keep(oidc.arrivals, browser, subject)
    return "new", None


def oidc_register(body, browser):
    """Create the account of someone the provider has just confirmed, once they have chosen a nickname."""
    if REGISTRATION == "closed":
        raise Refused(403, "Only the administrator creates accounts")
    name = new_name(text(body, "name"))
    subject = oidc.take(oidc.arrivals, browser)
    if not subject:
        raise Refused(403, "Sign in with the provider again")
    try:
        return open_account(name, language(body), subject=subject)
    except Refused:
        # The nickname may be taken: they can try another one
        oidc.keep(oidc.arrivals, browser, subject)
        raise


def login(body):
    name, password = text(body, "name").strip().lower(), text(body, "password")
    with database() as db:
        account = db.execute("SELECT n, password FROM accounts WHERE name=?", (name,)).fetchone()
    check_password(name, password, account and account[1])
    with write_lock, database() as db:
        # The password may have been changed while it was being checked
        current = db.execute("SELECT active, disabled FROM accounts WHERE n=? AND password=?", account).fetchone()
        if not current:
            raise Refused(403, "Wrong name or password")
        if current[1]:
            raise Refused(410, "This account is deactivated")
        if not current[0]:
            raise Refused(423, "The administrator has not activated this account yet")
        return log_in(db, account[0])


def set_password(db, account, password):
    """Other devices are signed out."""
    db.execute("UPDATE accounts SET password=?, reset=NULL, reset_until=NULL WHERE n=?", (password, account))
    db.execute("UPDATE emails SET reset=NULL, reset_until=NULL WHERE account=?", (account,))
    db.execute("DELETE FROM logins WHERE account=?", (account,))
    mcp.end(db, account)
    return log_in(db, account)


def check_current(account, body):
    with database() as db:
        stored = db.execute("SELECT password FROM accounts WHERE n=?", (account["id"],)).fetchone()[0]
    check_password(account["name"], text(body, "current"), stored)


def change_password(account, body):
    check_current(account, body)
    password = new_password(body)
    with write_lock, database() as db:
        return set_password(db, account["id"], password)


def reset_password(body):
    code = fingerprint(text(body, "code"))
    # Given by the administrator, or sent by e-mail
    query = (
        "SELECT n FROM accounts WHERE reset=:code AND reset_until>:now AND active=1 UNION "
        "SELECT a.n FROM accounts a JOIN emails e ON e.account=a.n "
        "WHERE e.reset=:code AND e.reset_until>:now AND a.active=1 AND a.admin=0"
    )
    with database() as db:
        if not db.execute(query, {"code": code, "now": int(time.time())}).fetchone():
            raise Refused(403, "This link is no longer valid")
    password = new_password(body)
    with write_lock, database() as db:
        account = db.execute(query, {"code": code, "now": int(time.time())}).fetchone()
        if not account:
            raise Refused(403, "This link is no longer valid")
        # The link of a new account was only sent to its address
        confirm_pending(db, code)
        return set_password(db, account[0], password)


def forgotten(body):
    """Send a password link, if this account can have one. The request has already been answered."""
    name, code = text(body, "name").strip().lower(), secrets.token_urlsafe(24)
    with write_lock, database() as db:
        found = db.execute(
            "SELECT a.n, e.address FROM accounts a JOIN emails e ON e.account=a.n "
            "WHERE a.name=? AND a.active=1 AND a.admin=0 AND e.address IS NOT NULL",
            (name,),
        ).fetchone()
        # Past the limit, the last link that was sent keeps working
        if not found or not mailer.allowed((("forgotten", found[0]), 5, 3600), (("forgotten", found[1].lower()), 10, 3600)):
            return
        db.execute(
            "UPDATE emails SET reset=?, reset_until=? WHERE account=?",
            (fingerprint(code), int(time.time()) + MAILED_RESET, found[0]),
        )
    mailer.send("forgotten", language(body), found[1], name, "#code=" + code)


def confirm_address(body):
    with write_lock, database() as db:
        if not confirm_pending(db, fingerprint(text(body, "code"))):
            raise Refused(403, "This link is no longer valid")
    return {"ok": True}


def read_address(account):
    with database() as db:
        row = db.execute("SELECT address, pending, messages FROM emails WHERE account=?", (account["id"],)).fetchone()
    result = {"enabled": mailer.ENABLED, "address": row and row[0], "pending": row and row[1], "messages": bool(row and row[2])}
    return {**result, "failed": mailer.failed} if account["admin"] else result


def change_address(account, body):
    """Add or replace the address of the account. An empty one deletes it."""
    if body.get("email") == "":
        with write_lock, database() as db:
            db.execute("DELETE FROM emails WHERE account=?", (account["id"],))
        return {"ok": True}
    address = new_address(body)
    if not address:
        raise Refused(422, "Check the e-mail address")
    check_current(account, body)
    return send_confirmation(account, address, body)


def send_again(account, body):
    pending = read_address(account)["pending"]
    if not pending or not mailer.ENABLED:
        raise Refused(404, "No address to confirm")
    return send_confirmation(account, pending, body)


def send_confirmation(account, address, body):
    if not may_confirm(account["id"], address):
        raise Refused(429, "Too many attempts")
    code = secrets.token_urlsafe(24)
    with write_lock, database() as db:
        set_pending(db, account["id"], address, language(body), code)
    mailer.send("address", language(body), address, account["name"], "#mail=" + code)
    return {"ok": True}


def accept_messages(account, body):
    """Whether the person wants the messages of the administrator. Deleting the address also forgets the answer."""
    accepted = body.get("accepted")
    if not isinstance(accepted, bool):
        raise ValueError
    with write_lock, database() as db:
        if not db.execute("UPDATE emails SET messages=? WHERE account=?", (accepted, account["id"])).rowcount:
            raise Refused(404, "No address")
    return {"ok": True}


def read_names(account):
    with database() as db:
        first, last = db.execute("SELECT first, last FROM accounts WHERE n=?", (account["id"],)).fetchone()
    return {"first": first, "last": last}


def change_names(account, body):
    first, last = (one_line(body, field, NAME_LENGTH) for field in ("first", "last"))
    with write_lock, database() as db:
        db.execute("UPDATE accounts SET first=?, last=? WHERE n=?", (first, last, account["id"]))
    return {"ok": True}


def write_to(body):
    """Send a message of the administrator, separately, to the chosen accounts that agreed to receive them."""
    names, subject, message = body.get("names"), one_line(body, "subject", SUBJECT_LENGTH), text(body, "text", MESSAGE_LENGTH)
    message = message.replace("\r\n", "\n").strip()
    if any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\n\t" for c in message):
        raise ValueError
    if not subject or not message or not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError
    with database() as db:
        # Whatever the page asks for, nobody else receives it
        recipients = [(address, lang) for name, address, lang in db.execute(
            "SELECT a.name, e.address, e.lang FROM accounts a JOIN emails e ON e.account=a.n "
            "WHERE a.active=1 AND e.messages=1 AND e.address IS NOT NULL ORDER BY a.name"
        ) if name in names]
    if not recipients or not mailer.ENABLED:
        raise Refused(404, "Nobody accepts messages")
    refusal = mailer.broadcast(subject, message, recipients)
    if refusal:
        raise Refused(*refusal)
    return {"ok": True, "total": len(recipients)}


def send_test(account, body):
    """Sent while the administrator waits, to tell them whether the settings work."""
    address = read_address(account)["address"]
    if not address or not mailer.ENABLED:
        raise Refused(404, "No confirmed address")
    try:
        mailer.deliver("test", language(body), address)
    except Exception as error:
        print("E-mail not sent:", type(error).__name__, file=sys.stderr, flush=True)
        raise Refused(502, "The e-mail was not sent") from None
    return {"ok": True, "address": address}


def manage(account, action, body):
    """What an administrator can do with the other accounts."""
    administrator = account["id"]
    if action == "promote":
        # A borrowed phone is not enough to name an administrator
        check_current(account, body)
    name, address = new_name(text(body, "name")), new_address(body) if action == "create" else None
    if action == "create" and address:
        with write_lock, database() as db:
            account = add_account(db, name)
            code = reset_code(db, account)
            # Choosing a password through this link also confirms the address
            set_pending(db, account, address, language(body), code)
        mailer.send("invited", language(body), address, name, "#code=" + code)
        # Not given to the administrator: only the owner of the address must be able to confirm it
        return {"sent": address}
    with write_lock, database() as db:
        # Two administrators may be removing each other: the first one wins, so that one always remains
        if not db.execute("SELECT 1 FROM accounts WHERE n=? AND admin=1 AND active=1", (administrator,)).fetchone():
            raise Refused(403, "Request refused")
        if action == "create":
            return {"code": reset_code(db, add_account(db, name))}
        if action in ("appoint", "dismiss"):
            # The role does not open the accounts, so naming a content manager asks for no password
            named = action == "appoint"
            changed = db.execute(
                "UPDATE accounts SET manager=? WHERE name=? AND admin=0 AND manager=? AND (active=1 OR NOT ?)", (named, name, not named, named))
            if not changed.rowcount:
                raise Refused(404, "No such account")
            return {"ok": True}
        if action in ("demote", "deactivate", "reactivate"):
            kind = "n!=? AND admin>=?"
            values = (name, administrator, action == "demote")
        else:
            # An administrator is only reset from the server
            kind, values = "admin=0", (name,)
        account = db.execute(f"SELECT n, active, disabled FROM accounts WHERE name=? AND {kind}", values).fetchone()
        if action == "demote":
            if not account:
                raise Refused(404, "No such account")
            db.execute("UPDATE accounts SET admin=0 WHERE n=?", (account[0],))
            return {"ok": True}
        state = account and ("active" if account[1] else "disabled" if account[2] else "waiting")
        if state != {"link": "active", "promote": "active", "deactivate": "active", "reactivate": "disabled"}.get(action, "waiting"):
            raise Refused(404, "No such account")
        if action == "link":
            return {"code": reset_code(db, account[0])}
        if action == "promote":
            if not db.execute(
                "SELECT 1 FROM accounts WHERE n=? AND (password IS NOT NULL OR n IN (SELECT account FROM identities))", (account[0],)
            ).fetchone():
                # Their first link stops working below, and nobody could give them another one
                raise Refused(409, "This person has not chosen a password yet")
            db.execute("UPDATE accounts SET admin=1, manager=0, reset=NULL, reset_until=NULL WHERE n=?", (account[0],))
            db.execute("UPDATE emails SET reset=NULL, reset_until=NULL WHERE account=?", (account[0],))
            return {"ok": True}
        if action == "deactivate":
            # Nothing is erased, but every device is signed out and no link works any more
            db.execute("UPDATE accounts SET active=0, disabled=1, reset=NULL, reset_until=NULL WHERE n=?", (account[0],))
            db.execute("UPDATE emails SET reset=NULL, reset_until=NULL WHERE account=?", (account[0],))
            db.execute("DELETE FROM logins WHERE account=?", (account[0],))
            mcp.end(db, account[0])
            return {"ok": True}
        if action == "reactivate":
            db.execute("UPDATE accounts SET active=1, disabled=0 WHERE n=?", (account[0],))
            return {"ok": True}
        if action == "activate":
            db.execute("UPDATE accounts SET active=1 WHERE n=?", (account[0],))
            email = db.execute("SELECT address, lang FROM emails WHERE account=?", (account[0],)).fetchone()
        else:
            # Never activated, so it holds no data
            db.execute("DELETE FROM accounts WHERE n=?", (account[0],))
            db.execute("DELETE FROM emails WHERE account=?", (account[0],))
            db.execute("DELETE FROM identities WHERE account=?", (account[0],))
            return {"ok": True}
    if not mailer.ENABLED:
        return {"ok": True}
    told = bool(email and email[0])
    if told:
        mailer.send("activated", email[1], email[0], name)
    return {"ok": True, "told": told}


def hide(body):
    """Hide a public session from everyone but its creator, or show it again. Its content does not change."""
    name, item_id, hidden = text(body, "name"), text(body, "id"), body.get("hidden")
    if not isinstance(hidden, bool):
        raise ValueError
    with write_lock, database() as db:
        changed = db.execute(
            "UPDATE items SET hidden=? WHERE kind='seances' AND public=1 AND id=? "
            "AND owner=(SELECT n FROM accounts WHERE name=?)",
            (hidden, item_id, name),
        ).rowcount
    if not changed:
        raise Refused(404, "No such session")
    return {"ok": True}


def hide_template(account, body):
    """Hide a provided or shared template or exercise from everyone, or show it again."""
    template, hidden = text(body, "id"), body.get("hidden")
    if not isinstance(hidden, bool):
        raise ValueError
    with write_lock, database() as db:
        row = db.execute("SELECT kind FROM items WHERE owner=? AND id=? AND content IS NOT NULL", (COMMON, template)).fetchone()
        if not row and not PROVIDED_ID.fullmatch(template):
            raise ValueError
        if hidden:
            changed = db.execute("INSERT OR IGNORE INTO hidden_templates VALUES(?)", (template,)).rowcount
        else:
            changed = db.execute("DELETE FROM hidden_templates WHERE id=?", (template,)).rowcount
        if changed:
            kind = row[0] if row else {"type": "biblio", "modele": "modeles", "cycle": "cyclesmodeles"}[template.split("-")[0]]
            changes.note(db, account["name"], "hide" if hidden else "show", kind, None, changes.current(db, kind, template, COMMON), template)
    return {"ok": True}


def version_of(content):
    return hashlib.sha256(content.encode()).hexdigest()[:16]


def change_shared(account, body):
    """Add, change, delete, restore or take back a shared exercise or template. Whoever manages the content can do it, whoever added it."""
    action, kind, item_id, item = body.get("action"), body.get("kind"), text(body, "id", 40), body.get("item")
    if kind not in TEMPLATE_KINDS or not re.fullmatch(r"[a-z0-9-]+", item_id):
        raise ValueError
    if action in ("add", "change") and (not isinstance(item, dict) or item.get("id") != item_id):
        raise ValueError
    with write_lock, database() as db:
        # The role may have been removed since the request began
        if not db.execute("SELECT 1 FROM accounts WHERE n=? AND active=1 AND (admin=1 OR manager=1)", (account["id"],)).fetchone():
            raise Refused(403, "Request refused")
        row = db.execute("SELECT n, content FROM items WHERE owner=? AND kind=? AND id=?", (COMMON, kind, item_id)).fetchone()
        before = json.loads(row[1]) if row and row[1] else None
        if action == "add":
            mine = body.get("move") is True and db.execute(
                "SELECT n FROM items WHERE owner=? AND kind=? AND id=? AND content IS NOT NULL", (account["id"], kind, item_id)).fetchone()
            item = common_item(db, kind, item)
            store(db, COMMON, kind, item["id"], compact(item))
            if mine:
                leave_moved(db, mine[0])
                move_uses(db, kind, (account["id"], item_id), (COMMON, item["id"]))
        elif action == "restore":
            last = row and row[1] is None and db.execute(
                "SELECT r.content FROM revisions r JOIN items i ON i.n=r.item WHERE i.n=? AND i.public=0 AND r.content IS NOT NULL ORDER BY r.n DESC LIMIT 1",
                (row[0],)).fetchone()
            if not last:
                raise Refused(404, "Nothing to restore")
            store(db, COMMON, kind, item_id, last[0])
        elif action in ("change", "delete", "take"):
            # Someone else may have changed it since this phone read it
            if not row or row[1] is None or version_of(row[1]) != body.get("v"):
                raise Refused(409, "Changed by someone else")
            if action == "change":
                store(db, COMMON, kind, item_id, compact(shareable(item)))
                count_draft(db, account["id"], body)
            elif action == "delete":
                store(db, COMMON, kind, item_id, None)
            else:
                mine = db.execute("SELECT content FROM items WHERE owner=? AND kind=? AND id=?", (account["id"], kind, item_id)).fetchone()
                new_id = secrets.token_hex(6) if mine and mine[0] is not None else item_id
                store(db, account["id"], kind, new_id, compact({**json.loads(row[1]), "id": new_id}))
                leave_moved(db, row[0])
                move_uses(db, kind, (COMMON, item_id), (account["id"], new_id))
                item_id = new_id
            if action != "change":
                db.execute("DELETE FROM hidden_templates WHERE id=?", (body["id"],))
        else:
            raise ValueError
        # Everyone receives the whole list, so what would not fit in it is refused
        count, size = db.execute("SELECT count(*), total(length(CAST(content AS BLOB))) FROM items WHERE owner=? AND content IS NOT NULL", (COMMON,)).fetchone()
        if action in ("add", "change", "restore") and (count > PUBLIC_ITEMS or size > PUBLIC_BYTES):
            raise Refused(507, "Too much shared content")
        shared_id = item["id"] if action == "add" else body["id"]
        changes.note(db, account["name"], action, kind, None if action == "add" else before, changes.current(db, kind, shared_id, COMMON), shared_id)
    return {"ok": True, "id": item["id"] if action == "add" else item_id}


def read_exercise(value):
    """An exercise in both languages, with only the expected fields. The page checks the timer again when it reads it."""
    if not isinstance(value, dict):
        raise ValueError
    clean = {"cat": text(value, "cat"), "min": value.get("min"), "pour": value.get("pour"), "ch": value.get("ch")}
    if type(clean["min"]) is not int or not 1 <= clean["min"] <= 600 or clean["pour"] not in DISCIPLINES:
        raise ValueError
    if clean["ch"] is not None and not isinstance(clean["ch"], dict):
        raise ValueError
    if "mep" in value:
        if type(value["mep"]) is not int or not 0 <= value["mep"] <= 30:
            raise ValueError
        clean["mep"] = value["mep"]
    if "theme" in value:
        if value["theme"] not in THEMES:
            raise ValueError
        clean["theme"] = value["theme"]
    for language in ("fr", "en"):
        words = value.get(language)
        if not isinstance(words, dict) or not isinstance(words.get("nom"), str) or len(words["nom"]) > 200:
            raise ValueError
        lines = words.get("lignes")
        if not isinstance(lines, list) or len(lines) > EXERCISE_LINES \
                or not all(isinstance(line, str) and len(line) <= EXERCISE_LINE for line in lines):
            raise ValueError
        clean[language] = {"nom": words["nom"].strip(), "lignes": lines}
    # No language is required: the page shows the words of the other one
    if not clean["fr"]["nom"] and not clean["en"]["nom"]:
        raise ValueError
    return clean


def read_session_template(value):
    """A session template in both languages, with only the expected fields."""
    if not isinstance(value, dict) or value.get("disc") not in ("statique", "dynamique"):
        raise ValueError
    clean = {"disc": value["disc"]}
    for key in ("debut", "fin"):
        if not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", text(value, key)):
            raise ValueError
        clean[key] = value[key]
    if "niv" in value:
        levels = value["niv"]
        if not isinstance(levels, list) or len(levels) > 50 \
                or not all(isinstance(code, str) and re.fullmatch(r"[A-Z0-9]{2,8}", code) for code in levels):
            raise ValueError
        clean["niv"] = levels
    for language in ("fr", "en"):
        words = value.get(language)
        if not isinstance(words, dict) or not all(
            isinstance(words.get(key), str) and len(words[key]) <= longest for key, longest in (("titre", 200), ("note", 1000))
        ):
            raise ValueError
        clean[language] = {key: words[key].strip() for key in ("titre", "note")}
    if not clean["fr"]["titre"] and not clean["en"]["titre"]:
        raise ValueError
    exercises = value.get("ex")
    if not isinstance(exercises, list) or not 1 <= len(exercises) <= 100:
        raise ValueError
    return {**clean, "ex": [read_exercise(exercise) for exercise in exercises]}


# What is stored of each kind: its field in the request, its table, its identifiers, how it is read, and its largest size
PROVIDED = {
    "exercise": ("provided_exercises", r"type-[1-9][0-9]{0,2}", read_exercise, EXERCISE_BYTES),
    "session": ("provided_sessions", r"modele-[1-9][0-9]{0,2}", read_session_template, SESSION_TEMPLATE_BYTES),
}


def change_provided(kind, account, body):
    """Change a provided exercise or session template for everyone, in both languages, or delete it, or undo either.
    "base" is the provided one the change was made from: the page compares it with its own after an update."""
    table, pattern, read, largest = PROVIDED[kind]
    item = text(body, "id")
    if not re.fullmatch(pattern, item) or ("deleted" in body) == (kind in body):
        raise ValueError
    content, deleted = None, body.get("deleted")
    if "deleted" in body:
        if not isinstance(deleted, bool) or deleted and item == INTRODUCTION:
            raise ValueError
    elif body[kind] is not None:
        content = json.dumps({**read(body[kind]), "base": read(body.get("base"))}, ensure_ascii=False)
        if len(content.encode()) > largest:
            raise ValueError
    with write_lock, database() as db:
        shared_kind = {"exercise": "biblio", "session": "modeles"}[kind]
        before = changes.current(db, shared_kind, item, COMMON)
        db.execute(f"INSERT OR IGNORE INTO {table}(id) VALUES(?)", (item,))
        if "deleted" in body:
            # Its changes are kept, to find them again if it is restored
            db.execute(f"UPDATE {table} SET deleted=? WHERE id=?", (deleted, item))
        else:
            db.execute(f"UPDATE {table} SET content=? WHERE id=?", (content, item))
            count_draft(db, account["id"], body)
        db.execute(f"DELETE FROM {table} WHERE content IS NULL AND deleted=0")
        action = ("delete" if deleted else "restore") if "deleted" in body else "change" if content else "reset"
        changes.note(db, account["name"], action, shared_kind, before, changes.current(db, shared_kind, item, COMMON), item)
    return {"ok": True}


def change_level(account, body):
    """Store the goals of a level for everyone. Without goals, a provided level gets the values of the page back,
    and an added one disappears."""
    code, level = text(body, "code"), body.get("level")
    if not re.fullmatch(r"[A-Z0-9]{2,8}", code):
        raise ValueError
    if level is None:
        with write_lock, database() as db:
            before = changes.current(db, "niveaux", code)
            db.execute("DELETE FROM levels WHERE code=?", (code,))
            after = changes.current(db, "niveaux", code)
            changes.note(db, account["name"], "reset" if after else "delete", "niveaux", before, after, code)
        return {"ok": True}
    if not isinstance(level, dict):
        raise ValueError
    clean = {}
    for key, highest in GOALS.items():
        if key in level:
            if type(level[key]) is not int or not 1 <= level[key] <= highest:
                raise ValueError
            clean[key] = level[key]
    for key in ("nom", "autres"):
        if key in level:
            clean[key] = text(level, key)
    # A series needs its three values, and nothing can follow a static breath-hold that does not exist
    if len({"n", "m", "inter"} & set(clean)) in (1, 2) or "puis" in clean and "stat" not in clean \
            or "puisT" in clean and "puis" not in clean or not set(clean) - {"nom"}:
        raise ValueError
    if level.get("masque") is True:
        clean["masque"] = True
    with write_lock, database() as db:
        known = [row[0] for row in db.execute("SELECT code FROM levels")]
        if code not in known and len(known) >= MAX_LEVELS:
            raise Refused(507, "Too many levels")
        before = changes.current(db, "niveaux", code)
        db.execute("INSERT OR REPLACE INTO levels VALUES(?,?)", (code, json.dumps(clean, ensure_ascii=False)))
        was, hidden = bool(before and before.get("masque")), "masque" in clean
        only_hidden = before and {**before, "masque": 0} == {**clean, "masque": 0}
        changes.note(db, account["name"], "add" if not before else "change" if was == hidden or not only_hidden else "hide" if hidden else "show",
                     "niveaux", before, clean, code)
    return {"ok": True}


def change_sheet(account, body):
    """Store the default texts of the safety page for everyone, in both languages. What is left out gets the text of the page back."""
    clean = {}
    for language in ("fr", "en"):
        texts = body.get(language)
        if not isinstance(texts, dict):
            raise ValueError
        clean[language] = {}
        for key in SHEET_FIELDS:
            if key not in texts:
                continue
            lines = texts[key]
            if not isinstance(lines, list) or not all(isinstance(line, str) and line.strip() for line in lines):
                raise ValueError
            if len("\n".join(lines)) > SHEET_TEXT or not lines and key not in SHEET_OPTIONAL:
                raise ValueError
            clean[language][key] = lines
    with write_lock, database() as db:
        before = changes.current(db, "secu")
        for language, texts in clean.items():
            db.execute("INSERT OR REPLACE INTO sheet_texts VALUES(?,?)", (language, json.dumps(texts, ensure_ascii=False)))
        changes.note(db, account["name"], "change" if any(clean.values()) else "reset", "secu", before, changes.current(db, "secu"))
    return {"ok": True}


def change_goals_text(account, body):
    """Store the default text under the goals for everyone, in both languages. It can be empty. None gives the text of the page back."""
    texts = {language: body.get(language, 0) for language in ("fr", "en")}
    for content in texts.values():
        if content is not None and (not isinstance(content, str) or len(content) > GOALS_TEXT):
            raise ValueError
    with write_lock, database() as db:
        before = changes.current(db, "avis")
        for language, content in texts.items():
            if content is None:
                db.execute("DELETE FROM goals_texts WHERE language=?", (language,))
            else:
                db.execute("INSERT OR REPLACE INTO goals_texts VALUES(?,?)", (language, content))
        changes.note(db, account["name"], "reset" if set(texts.values()) == {None} else "change", "avis", before, changes.current(db, "avis"))
    return {"ok": True}


def create_admin(name):
    """Command line: create the administrator, or let them choose a new password."""
    try:
        name = new_name(name)
    except ValueError:
        sys.exit("The name needs 3 to 30 characters: letters without accents, digits, dot, dash or underscore.")
    with write_lock, database() as db:
        account = db.execute("SELECT n, admin FROM accounts WHERE name=?", (name,)).fetchone()
        if account and not account[1]:
            sys.exit("This name already belongs to an ordinary account. Choose another one.")
        if account:
            number = account[0]
            # Whoever manages the server has the last word, even if another administrator deactivated them
            db.execute("UPDATE accounts SET active=1, disabled=0 WHERE n=?", (number,))
        else:
            number = add_account(db, name, admin=True)
            claim_shared(db)
        code = reset_code(db, number)
    print(f"To choose the password of {name}, add this to the address of the app. It works once, for 24 hours:")
    print(f"/#code={code}")


def read_all(owner):
    result = {kind: [] for kind in KINDS}
    deleted, versions = [], {}
    with database() as db:
        watched = sharing.watched(db, owner) if ACCOUNTS else ()
        for n, kind, item_id, content in db.execute(
            "SELECT n, kind, id, content FROM items WHERE owner=? ORDER BY n", (owner,)
        ):
            if content is None:
                deleted.append(f"{kind}/{item_id}")
            else:
                result[kind].append(json.loads(content))
                if n in watched:
                    versions[item_id] = version_of(content)
        hidden = [row[0] for row in db.execute("SELECT id FROM items WHERE owner=? AND public=1 AND hidden=1", (owner,))]
        # Without accounts, everything is common to everyone, so the exact numbers are too
        uses = {"since": counted_since(db), "mine": read_uses(db, owner), **({} if ACCOUNTS else {"shared": read_uses(db, COMMON)})}
    # "hidden": the reader's public sessions that the administrator has hidden from everyone else.
    # "versions": of the sessions someone else can change. The phone sends back the one its changes were made from
    return {**result, "supprimes": deleted, "uses": uses, **({"hidden": hidden, "versions": versions} if ACCOUNTS else {})}


@lru_cache(maxsize=1)
def prepare_page(_modified):
    """The page with its version and its fingerprint, which tells an open page that the server has another one."""
    content = (STATIC / "index.html").read_text(encoding="utf-8")
    fingerprint = hashlib.sha256((VERSION + content).encode()).hexdigest()[:16]
    start = '<html lang="fr"'
    return content.replace(start, f'{start} data-page="{fingerprint}" data-version="{VERSION}"', 1).encode(), fingerprint


def page():
    return prepare_page((STATIC / "index.html").stat().st_mtime_ns)


# When the instructor is at the pool, their group and what comes from their debriefs stay private
PRIVATE_FIELDS = ("date", "faite", "nageurs", "couloirs", "t25", "prep", "repris")


def shown_to_others(content):
    return without_links({k: v for k, v in json.loads(content).items() if k not in PRIVATE_FIELDS})


def read_public(reader, manages):
    """Sessions that other accounts have made public, with the name of their creator.
    Only who manages the content receives the hidden ones, to be able to show them again."""
    result, size = [], 0
    with database() as db:
        for content, name, hidden in db.execute(
            "SELECT i.content, a.name, i.hidden FROM items i JOIN accounts a ON a.n=i.owner "
            "WHERE i.kind='seances' AND i.public=1 AND a.active=1 AND i.owner!=? AND i.hidden<=? ORDER BY i.updated DESC, i.n DESC LIMIT ?",
            (reader, manages, PUBLIC_ITEMS),
        ):
            size += len(content.encode())
            if size > PUBLIC_BYTES:
                break
            result.append({"by": name, "session": shown_to_others(content), **({"hidden": True} if hidden else {})})
    return result


def read_shared(name, item_id):
    """One public session, for a link or a QR code, or None. The reason is never given: private, hidden and missing look the same."""
    with database() as db:
        row = db.execute(
            "SELECT i.content FROM items i JOIN accounts a ON a.n=i.owner "
            "WHERE i.kind='seances' AND i.public=1 AND i.hidden=0 AND i.content IS NOT NULL AND a.active=1 AND a.name=? AND i.id=?",
            (name, item_id),
        ).fetchone()
    return {"by": name, "session": shown_to_others(row[0])} if row else None


def read_templates(manages=False):
    """What is shared with everyone: added exercises and templates, and the provided ones that were hidden, changed or deleted.
    Only who manages the content receives the hidden and deleted ones, and what the changes were made from.
    With them, the goals of the levels, the text under them and the texts of the safety page that were changed."""
    items, gone, size = [], [], 0
    with database() as db:
        for kind, content in db.execute(
            "SELECT kind, content FROM items WHERE owner=? AND content IS NOT NULL AND (? OR id NOT IN (SELECT id FROM hidden_templates)) "
            "ORDER BY updated DESC, n DESC LIMIT ?", (COMMON, manages, PUBLIC_ITEMS)
        ):
            size += len(content.encode())
            if size > PUBLIC_BYTES:
                break
            # "v" tells whether someone else has changed it since
            items.append({"kind": kind, "item": json.loads(content), **({"v": version_of(content)} if manages else {})})
        if manages:
            gone = [{"kind": kind, "item": item} for kind, item, _ in deleted_items(db, COMMON, GONE_BYTES)]
        hidden = [row[0] for row in db.execute("SELECT id FROM hidden_templates ORDER BY id")]
        provided = {}
        for kind, (table, *_) in PROVIDED.items():
            provided[kind] = []
            for item, content, deleted in db.execute(f"SELECT id, content, deleted FROM {table} ORDER BY id"):
                change = json.loads(content) if content and (manages or not deleted) else {}
                if not manages:
                    change.pop("base", None)
                provided[kind].append({"id": item, **change, **({"deleted": True} if deleted else {})})
        levels = [{"code": code, **json.loads(content)} for code, content in db.execute("SELECT * FROM levels ORDER BY code")]
        sheet = {language: json.loads(content) for language, content in db.execute("SELECT * FROM sheet_texts ORDER BY language")}
        goals_text = dict(db.execute("SELECT * FROM goals_texts ORDER BY language").fetchall())
        uses = {"since": counted_since(db), "exact": bool(manages), "shared": read_uses(db, COMMON, manages)}
    return {"items": items, **({"gone": gone} if manages else {}), "hidden": hidden, "exercises": provided["exercise"], "sessions": provided["session"],
            "levels": levels, "sheet": sheet, "goalsText": goals_text, "uses": uses}


def read_versions(owner, kind, item_id):
    """The earlier versions of an item, the most recent first, with the time each was saved."""
    with database() as db:
        rows = db.execute(
            "SELECT r.updated, r.content FROM revisions r JOIN items i ON i.n=r.item WHERE i.owner=? AND i.kind=? AND i.id=? "
            "AND r.content IS NOT NULL AND r.content IS NOT i.content ORDER BY r.n DESC LIMIT ?",
            (owner, kind, item_id, REVISIONS),
        ).fetchall()
    return [{"saved": saved, "item": json.loads(content)} for saved, content in rows]


def deleted_items(db, owner, most):
    """The items deleted last, as they were just before. What was moved to or from the shared content is not deleted."""
    size = 0
    for kind, deleted, content in db.execute(
        "SELECT i.kind, i.updated, (SELECT r.content FROM revisions r WHERE r.item=i.n AND r.content IS NOT NULL ORDER BY r.n DESC LIMIT 1) AS last "
        "FROM items i WHERE i.owner=? AND i.content IS NULL AND i.public=0 AND last IS NOT NULL "
        "ORDER BY (SELECT max(r.n) FROM revisions r WHERE r.item=i.n) DESC LIMIT ?",
        (owner, DELETED_ITEMS),
    ):
        size += len(content.encode())
        if size > most:
            break
        yield kind, json.loads(content), deleted


def read_deleted(owner):
    """The items deleted last, with the time of their deletion."""
    with database() as db:
        return [{"kind": kind, "saved": deleted, "item": item} for kind, item, deleted in deleted_items(db, owner, DELETED_BYTES)]


def check_quota(db, owner, content, new):
    items, size = db.execute("SELECT count(*), total(length(content)) FROM items WHERE owner=?", (owner,)).fetchone()
    # What Claude proposed counts like the rest
    waiting, waiting_size = mcp.size(db, owner)
    items, size = items + waiting, size + waiting_size
    limited = owner not in (SHARED, COMMON) and not db.execute("SELECT admin FROM accounts WHERE n=?", (owner,)).fetchone()[0]
    if new and items >= (ACCOUNT_ITEMS if limited else MAX_ITEMS):
        raise OverflowError
    if limited:
        size += db.execute(
            "SELECT total(length(r.content)) FROM revisions r JOIN items i ON i.n=r.item WHERE i.owner=?", (owner,)
        ).fetchone()[0]
        if size + len(content) > ACCOUNT_BYTES:
            raise OverflowError


def write(owner, kind, item_id, item, public=False, seen=None, language="en"):
    """Store an item. None deletes it. The previous version is kept.
    "seen" is the version of a shared session that the phone had changed. Returns what the phone must know about such a session."""
    with write_lock, database() as db:
        answer = {}
        if kind == "seances":
            # A reviewed proposal arrives as an ordinary session: Claude can no longer correct it
            mcp.remove(db, owner, item_id)
            if item is None:
                sharing.end(db, owner, item_id)
            else:
                item, answer = keep_both(db, owner, item_id, item, seen, language)
        store(db, owner, kind, item_id, None if item is None else compact(item), public)
        if item is not None:
            count_uses(db, owner, links_of(kind, item))
        return answer


def keep_both(db, owner, item_id, item, seen, language):
    """What to store when the creator sends a session: theirs, unless someone else has changed it since they read it.
    Their version is then kept as another session, and only what the other person does not see is taken from it."""
    row = db.execute(
        "SELECT i.n, i.content, e.account FROM items i LEFT JOIN session_edits e ON e.session=i.n WHERE i.owner=? AND i.kind='seances' AND i.id=?",
        (owner, item_id)).fetchone()
    if not row or row[1] is None:
        return item, {}
    n, current, editor = row
    old, version = json.loads(current), version_of(current)
    mine, theirs = sharing.common_part(item), sharing.common_part(old)
    answer = {}
    # A page from before sharing does not say what it has read
    late = editor is not None and mine != theirs and seen != version and (seen is not None or editor != owner)
    if late:
        base = next((json.loads(content) for content, in db.execute("SELECT content FROM revisions WHERE item=? AND content IS NOT NULL ORDER BY n DESC", (n,))
                     if version_of(content) == seen), None)
        if not base or sharing.common_part(base) != mine:
            # The same identifier if it is sent again, because the answer was lost
            copy_id = hashlib.sha256(f"{n}:{compact(theirs)}:{compact(mine) if seen else ''}".encode()).hexdigest()[:12]
            copy = {**mine, "id": copy_id, "titre": str(item.get("titre") or "") + (" (copie)" if language == "fr" else " (copy)")}
            store(db, owner, "seances", copy_id, compact(copy))
            answer["kept"] = copy
        item = {**theirs, "ex": sharing.merge(old, theirs)["ex"] if isinstance(theirs.get("ex"), list) else theirs.get("ex"), **sharing.own_part(item)}
        answer["item"] = item
    elif editor is not None and mine != theirs:
        sharing.note_edit(db, n, owner)
    return item, {**answer, "v": version_of(compact(item))}


def save_shared(account, body):
    """A session changed by someone its creator lets change it. The creator finds the previous one in the earlier versions."""
    new = sharing.read_session(body.get("item"))
    with write_lock, database() as db:
        n, owner, item_id, content, public = sharing.find_editable(db, account["id"], text(body, "ref"))
        if version_of(content) != body.get("v"):
            raise Refused(409, "Changed by someone else")
        old = json.loads(content)
        item = sharing.merge(old, new)
        if item != old:
            store(db, owner, "seances", item_id, compact(item), public)
            sharing.note_edit(db, n, account["id"])
            count_uses(db, account["id"], links_of("seances", body["item"]))
    return {"ok": True}


def share(account, action, body):
    """Who has access to a session. The creator always receives the list as it is now."""
    refusal = None
    with write_lock, database() as db:
        if action == "answer":
            if not isinstance(body.get("accepted"), bool):
                raise ValueError
            sharing.answer(db, account["id"], text(body, "ref"), body["accepted"])
            return {"ok": True}
        item_id, edit = text(body, "id"), body.get("edit")
        if action == "people":
            sharing.find_session(db, account["id"], item_id)
        elif edit is not None and not isinstance(edit, bool) or action == "invite" and edit is None:
            raise ValueError
        elif action == "invite":
            refusal = sharing.invite(db, account["id"], item_id, text(body, "who", 254), edit, mailer.ENABLED)
        else:
            sharing.change_access(db, account["id"], item_id, text(body, "ref"), edit)
        shared = sharing.describe(db, account["id"]).get(item_id, {"people": []})
    # Raised here, so that the try is counted
    if refusal:
        raise refusal
    return {**shared, "address": mailer.ENABLED}


def store(db, owner, kind, item_id, content, public=False):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    previous = db.execute(
        "SELECT n, content, updated FROM items WHERE owner=? AND kind=? AND id=?", (owner, kind, item_id)
    ).fetchone()
    if previous:
        if previous[1] == content:
            return
        if content is not None:
            check_quota(db, owner, content, False)
        db.execute("INSERT INTO revisions(item, content, updated) VALUES(?,?,?)", previous)
        db.execute(
            "DELETE FROM revisions WHERE item=? AND n NOT IN "
            "(SELECT n FROM revisions WHERE item=? ORDER BY n DESC LIMIT ?)",
            (previous[0], previous[0], REVISIONS),
        )
        db.execute("UPDATE items SET content=?, updated=?, public=? WHERE n=?", (content, now, public, previous[0]))
    elif content is not None:
        check_quota(db, owner, content, True)
        db.execute(
            "INSERT INTO items(owner, kind, id, content, updated, public) VALUES(?,?,?,?,?,?)",
            (owner, kind, item_id, content, now, public),
        )
        if kind in COUNTED_KINDS:
            # The day it was added, so that it is not judged too early
            db.execute(
                "INSERT INTO uses(owner, kind, id, since) VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET since=excluded.since",
                (owner, kind, item_id, now[:10]))


def manages(account):
    """Whether this account manages the content shared with everyone."""
    return bool(account and (account["admin"] or account["manager"]))


def display_code(key):
    """The code of the link, made from the secret key of the phone: the students have the code, which cannot change the display.
    Nothing has to be remembered, so the same link works again after a restart."""
    return hashlib.sha256(b"display:" + key.encode()).hexdigest()[:32]


def read_display_state(state):
    """What the phone may send, and nothing else: no title, name, group, remark or reason for an incident."""
    def words(value, longest=1000):
        if not isinstance(value, str) or len(value) > longest:
            raise ValueError
        return value

    def number(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not -1e6 < value < 1e6:
            raise ValueError
        return value

    try:
        result = {"lang": "en" if state["lang"] == "en" else "fr"}
        if state.get("incident"):
            return {**result, "incident": True}
        lines, timer = state["safety"], state.get("timer")
        if not isinstance(lines, list) or len(lines) > DISPLAY_LINES:
            raise ValueError
        result.update(name=words(state["name"]), safety=[words(x, 2000) for x in lines])
        if timer is None:
            return {**result, "left": number(state["left"])}
        # way: 1 counts up, -1 counts down, 0 all the sets are done
        if timer["way"] not in (1, -1, 0) or timer["colour"] not in ("apnee", "recup", ""):
            raise ValueError
        return {**result, "timer": {
            **{k: words(timer[k]) for k in ("phase", "rank", "note")}, "way": timer["way"], "colour": timer["colour"],
            "running": timer["running"] is True, "seconds": number(timer["seconds"])}}
    except (KeyError, TypeError) as error:
        raise ValueError from error


def sweep_displays():
    """Erase the displays without news. Called with the lock."""
    limit = time.monotonic() - DISPLAY_SECONDS
    for code in [c for c, d in displays.items() if d["seen"] < limit]:
        del displays[code]


def sweep_later():
    """Also erase them when nobody asks for anything any more."""
    def work():
        with displays_lock:
            sweep_displays()
            if displays:
                sweep_later()

    timer = threading.Timer(DISPLAY_SECONDS / 10, work)
    timer.daemon = True
    timer.start()


def display_request(action, body, account):
    """Requests of the phone that runs the session. Each message replaces the previous one."""
    if action == "new":
        key = secrets.token_urlsafe(24)
        return {"key": key, "code": display_code(key)}
    key, now = body.get("key"), time.monotonic()
    if not isinstance(key, str) or not re.fullmatch(r"[\w-]{32}", key, re.ASCII):
        raise ValueError
    code = display_code(key)
    if action == "stop":
        with displays_lock:
            # Kept as ended for a while: a message that was late on the network must not open it again
            if code in displays:
                displays[code].update(state=None, seen=now)
        return {"ok": True}
    order, sent, clock = body.get("n"), body.get("sent"), body.get("clock")
    if any(isinstance(x, bool) or not isinstance(x, int) or not 0 <= x < 2**53 for x in (order, sent)) or not isinstance(clock, str):
        raise ValueError
    state = read_display_state(body.get("state"))
    with displays_lock:
        sweep_displays()
        display = displays.get(code)
        if display is None:
            owner = account and account["id"]
            others = [c for c, d in displays.items() if d["owner"] == owner]
            if len(others) >= (DISPLAYS_ACCOUNT if account else DISPLAYS_OTHERS):
                # An ended one leaves its place, then the oldest of the same account. Without an account, nobody loses theirs to a stranger.
                old = [c for c in others if displays[c]["state"] is None] or (others if account else [])
                if not old:
                    raise Refused(429, "Too many displays")
                del displays[min(old, key=lambda c: displays[c]["seen"])]
            if not displays:
                sweep_later()
            display = displays[code] = {"owner": owner, "state": {}, "n": -1, "clock": None, "gaps": deque(maxlen=10)}
        elif display["state"] is None:
            raise Refused(410, "Ended")
        if order <= display["n"]:
            return {"n": display["n"]}
        # How late this message is, compared with the fastest of the last ones: the clocks of the two devices are never compared.
        # "clock" changes when the phone wakes up, because its clock may have been set again.
        if clock[:20] != display["clock"]:
            display["gaps"].clear()
            display["clock"] = clock[:20]
        gap = now - sent / 1000
        display["gaps"].append(gap)
        display.update(state=state, n=order, seen=now, sent=now - (gap - min(display["gaps"])))
    return {"n": order}


def read_display(code):
    """What the other screen shows, with its age in seconds, or None: unknown, ended and expired look the same."""
    with displays_lock:
        sweep_displays()
        display = displays.get(code)
        return display and display["state"] and {"age": round(time.monotonic() - display["sent"], 2), "state": display["state"]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ApneaDeck"
    sys_version = ""
    timeout = 60

    def log_message(self, *_):
        pass

    def reply(self, status, body, content_type="application/json; charset=utf-8", cookie=None, location=None, more=(), framed=FRAME_ANCESTORS):
        is_json = not isinstance(body, bytes)
        if is_json:
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for name, value in (
            ("Content-Type", content_type),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store" if is_json else "no-cache"),
            ("Content-Security-Policy", CSP + framed),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("X-Robots-Tag", "noindex"),
            *more,
        ):
            self.send_header(name, value)
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        if location is not None:
            self.send_header("Location", location)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def fail(self, error):
        path = urllib.parse.urlsplit(self.path).path
        print(self.command, path, type(error).__name__, error, file=sys.stderr, flush=True)
        self.reply(500, {"error": "Server error"})

    def token(self, name=COOKIE):
        match = re.search(rf"(?:^|;\s*){name}=([\w-]+)", self.headers.get("Cookie") or "")
        return match[1] if match else ""

    def cookie(self, token):
        # Browsers send Origin with every request that changes something
        secure = "" if (self.headers.get("Origin") or "").startswith("http://") else "; Secure"
        age = SESSION_DAYS * DAY if token else 0
        return f"{COOKIE}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax{secure}"

    def oidc_cookie(self, browser):
        # Lax, not Strict: the browser must send it when it comes back from the provider
        return f"{oidc.COOKIE}={browser}; Path=/; Max-Age={oidc.MINUTES_10}; HttpOnly; SameSite=Lax; Secure"

    def account(self):
        """The signed-in account, or None."""
        with database() as db:
            row = db.execute(
                "SELECT a.n, a.name, a.admin, a.manager FROM logins l JOIN accounts a ON a.n=l.account "
                "WHERE l.token=? AND l.until>? AND a.active=1",
                (fingerprint(self.token()), int(time.time())),
            ).fetchone()
        return row and {"id": row[0], "name": row[1], "admin": bool(row[2]), "manager": bool(row[3])}

    def send_all(self):
        if not ACCOUNTS:
            return self.reply(200, {**read_all(SHARED), "page": page()[1]})
        account = self.account()
        if not account:
            return self.reply(401, {**SIGN_IN, "page": page()[1]})
        # Without a mail server, an address that is already stored can still be deleted
        email = read_address(account)
        mail = bool(email["enabled"] or email["address"] or email["pending"])
        account = {**account, "mail": mail}
        if oidc.ENABLED:
            with database() as db:
                password, linked = db.execute(
                    "SELECT a.password IS NOT NULL, i.issuer IS ? FROM accounts a LEFT JOIN identities i ON i.account=a.n WHERE a.n=?",
                    (oidc.PROVIDER, account["id"]),
                ).fetchone()
            account["oidc"] = {"name": oidc.NAME, "linked": bool(linked), "password": bool(password)}
        with database() as db:
            # Read even when the connector is off: what was received can still be reviewed
            account["claude"], proposals = mcp.describe(db, account["id"]), mcp.proposals(db, account["id"])
            shared = {"sharing": sharing.describe(db, account["id"]), "received": sharing.received(db, account["id"], version_of),
                      "invitations": sharing.invitations(db, account["id"])}
        self.reply(200, {**read_all(account["id"]), **shared, "account": account, "proposals": proposals, "page": page()[1]})

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            if path == "/health":
                with database() as db:
                    db.execute("SELECT 1 FROM items")
                return self.reply(200, {"ok": True})
            if path == "/api":
                return self.send_all()
            history = re.fullmatch(r"/api/(?:deleted|versions/([a-z]+)/([a-z0-9-]{1,40}))", path)
            if history and (path == "/api/deleted" or history[1] in KINDS):
                account = self.account() if ACCOUNTS else None
                if ACCOUNTS and not account:
                    return self.reply(401, SIGN_IN)
                owner = account["id"] if ACCOUNTS else SHARED
                items = read_versions(owner, history[1], history[2]) if history[1] else read_deleted(owner)
                # The phone checks that the answer is about the account whose data it holds
                return self.reply(200, {"items": items, "account": owner if ACCOUNTS else None})
            history = re.fullmatch(r"/api/shared/([a-z]+)/([a-z0-9-]{1,40})", path)
            if history and history[1] in TEMPLATE_KINDS and ACCOUNTS:
                account = self.account()
                if not manages(account):
                    return self.reply(403, {"error": "Request refused"})
                return self.reply(200, {"items": read_versions(COMMON, history[1], history[2]), "account": account["id"]})
            log = re.fullmatch(r"/api/log(?:/([0-9]{1,15}))?", path)
            if log and ACCOUNTS:
                if not manages(self.account()):
                    return self.reply(403, {"error": "Request refused"})
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                before = query.get("before", [""])[0]
                with database() as db:
                    found = changes.read_one(db, int(log[1])) if log[1] else changes.read_page(
                        db, int(before) if re.fullmatch(r"[0-9]{1,15}", before) else None, "safety" in query)
                return self.reply(200, found) if found else self.reply(404, {"error": "Not found"})
            if path == "/api/public" and ACCOUNTS:
                account = self.account()
                return self.reply(200, read_public(account["id"], manages(account)) if account else read_public(SHARED, False))
            link = re.fullmatch(r"/api/public/([a-z0-9._-]{3,30})/([a-z0-9-]{1,40})", path)
            if link and ACCOUNTS:
                session = read_shared(link[1], link[2])
                return self.reply(200, session) if session else self.reply(404, {"error": "Not found"})
            display = re.fullmatch(r"/api/display/([0-9a-f]{32})", path)
            if display:
                shown = read_display(display[1])
                return self.reply(200, shown) if shown else self.reply(404, {"error": "Not found"})
            if path == "/api/templates" and ACCOUNTS:
                account = self.account()
                return self.reply(200, read_templates(manages(account)))
            if path == "/oidc/callback" and oidc.ENABLED and self.command == "GET":
                query = urllib.parse.urlsplit(self.path).query
                message, token = oidc_return(query, self.token(oidc.COOKIE), self.account())
                # The page explains what happened. The address of the provider's answer does not stay in the history
                return self.reply(303, {}, cookie=self.cookie(token) if token else None, location="/" + (message and "#oidc=" + message))
            if CLAUDE and self.command == "GET" and self.open_claude(path):
                return None
            if path == "/api/accounts" and ACCOUNTS:
                account = self.account()
                if not account or not account["admin"]:
                    return self.reply(403, {"error": "Request refused"})
                with database() as db:
                    rows = db.execute(
                        "SELECT a.name, a.admin, a.manager, a.active, coalesce(e.address, e.pending), e.address IS NOT NULL, a.disabled, "
                        "a.first, a.last, a.created, a.active AND e.address IS NOT NULL AND e.messages "
                        "FROM accounts a LEFT JOIN emails e ON e.account=a.n ORDER BY a.disabled, a.active, a.name"
                    ).fetchall()
                return self.reply(200, [
                    {"name": n, "admin": bool(a), "manager": bool(g), "active": bool(v), "email": e, "confirmed": bool(c), "disabled": bool(d),
                     "first": first, "last": last, "created": created, "messages": bool(messages)}
                    for n, a, g, v, e, c, d, first, last, created, messages in rows
                ])
            if path == "/api/names" and ACCOUNTS:
                account = self.account()
                return self.reply(200, read_names(account)) if account else self.reply(401, SIGN_IN)
            if path == "/api/messages" and ACCOUNTS:
                account = self.account()
                if not account or not account["admin"]:
                    return self.reply(403, {"error": "Request refused"})
                return self.reply(200, mailer.progress)
            if path == "/api/email" and ACCOUNTS:
                account = self.account()
                return self.reply(200, read_address(account)) if account else self.reply(401, SIGN_IN)
            if path in FILES:
                name, content_type = FILES[path]
                return self.reply(200, page()[0] if path == "/" else (STATIC / name).read_bytes(), content_type)
            self.reply(404, {"error": "Not found"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            self.fail(error)

    do_HEAD = do_GET

    def open_claude(self, path):
        """The addresses Claude needs to sign in. False when it is another one."""
        if path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
            self.reply(200, mcp.resource_metadata())
        elif path == "/.well-known/oauth-authorization-server":
            self.reply(200, mcp.server_metadata())
        elif path == "/mcp":
            self.reply(405, {"error": "Use POST"}, more=(("Allow", "POST"),))
        elif path == "/oauth/authorize":
            try:
                self.reply(303, {}, location=mcp.authorize(urllib.parse.urlsplit(self.path).query))
            except mcp.OAuthError as error:
                self.reply(400, {"error": error.code, "error_description": error.description})
        elif path == "/oauth/allow":
            # The ordinary page, which no other site can show in a frame: a hidden button could be tapped by mistake
            self.reply(200, page()[0], FILES["/"][1], more=(("X-Frame-Options", "DENY"),), framed="'none'")
        else:
            return False
        return True

    def serve_claude(self, path):
        """What Claude sends from Anthropic's servers. The sign-in cookie is never read here, and the log never holds what was received."""
        body = self.read_body(MCP_BYTES if path == "/mcp" else FORM_BYTES)
        if body is None:
            return None
        try:
            if path == "/oauth/register":
                return self.reply(201, mcp.register(body))
            if path == "/oauth/token":
                with write_lock, database() as db:
                    result = mcp.exchange(db, body.decode("ascii"))
                if isinstance(result, mcp.OAuthError):
                    raise result
                return self.reply(200, result)
            if self.headers.get("Origin", mcp.URL) not in (mcp.URL, "https://claude.ai"):
                return self.reply(403, {"error": "Request refused"})
            found = re.fullmatch(r"Bearer +([A-Za-z0-9_-]{20,200})", self.headers.get("Authorization") or "", re.IGNORECASE)
            with database() as db:
                access = found and mcp.find_access(db, found[1])
            if not access:
                error = "invalid_token" if self.headers.get("Authorization") else None
                return self.reply(401, {"error": error or "unauthorized"}, more=(("WWW-Authenticate", mcp.challenge(error)),))
            account, debriefs, used = access
            if mcp.too_many(account):
                return self.reply(429, {"error": "Too many requests"}, more=(("Retry-After", "60"),))
            if used < time.time() - 60:
                with write_lock, database() as db:
                    mcp.note_use(db, account)
            status, result = mcp.answer(body, self.headers, (account, bool(debriefs)), VERSION, database, write_lock, check_quota)
            return self.reply(status, b"" if result is None else result)
        except mcp.OAuthError as error:
            self.reply(400, {"error": error.code, **({"error_description": error.description} if error.description else {})})
        except UnicodeDecodeError:
            self.reply(400, {"error": "invalid_request"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            print(self.command, path, type(error).__name__, file=sys.stderr, flush=True)
            self.reply(500, {"error": "server_error"})

    def read_body(self, most=MAX_BYTES):
        """The body of the request, or None once the request has been refused."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if self.headers.get("Transfer-Encoding"):
            # Sent in pieces, without a length
            length = -1
        if not 0 <= length <= most:
            self.close_connection = True
            self.reply(413, {"error": "Too large"})
            return None
        return self.rfile.read(length)

    def do_POST(self):
        """Account requests, those of Claude and those of the student display."""
        path = urllib.parse.urlsplit(self.path).path
        if CLAUDE and path in ("/mcp", "/oauth/register", "/oauth/token"):
            return self.serve_claude(path)
        body = self.read_body()
        if body is None:
            return
        display = re.fullmatch(r"/api/display/(new|send|stop)", path)
        if display and self.headers.get("X-Apnea-Deck") == "1":
            return self.change_display(display[1], body)
        action = re.fullmatch(r"/api/account/([a-z]+)", path)
        if self.headers.get("X-Apnea-Deck") != "1" or not action or not ACCOUNTS:
            return self.reply(403, {"error": "Request refused"})
        try:
            body = json.loads(body)
            if not isinstance(body, dict):
                raise ValueError
            action, public = action[1], {"register": register, "login": login, "reset": reset_password}
            if action in public:
                token = public[action](body)
                if not token:
                    return self.reply(202, {"ok": True, "active": False})
                return self.reply(200, {"ok": True}, cookie=self.cookie(token))
            if action == "oidc" and oidc.ENABLED:
                url, browser = oidc_start()
                return self.reply(200, {"url": url}, cookie=self.oidc_cookie(browser))
            if action == "oidcnew" and oidc.ENABLED:
                token = oidc_register(body, self.token(oidc.COOKIE))
                if not token:
                    return self.reply(202, {"ok": True, "active": False})
                return self.reply(200, {"ok": True}, cookie=self.cookie(token))
            if action == "forgot" and mailer.ENABLED:
                text(body, "name")
                # The same answer, at the same time, whether the account exists or not
                self.reply(200, {"ok": True})
                self.wfile.flush()
                return self.after(forgotten, body)
            if action == "confirm":
                return self.reply(200, confirm_address(body))
            account = self.account()
            if action == "logout":
                with write_lock, database() as db:
                    db.execute("DELETE FROM logins WHERE token=?", (fingerprint(self.token()),))
                return self.reply(200, {"ok": True}, cookie=self.cookie(""))
            if not account:
                return self.reply(401, SIGN_IN)
            if action == "renew":
                with write_lock, database() as db:
                    db.execute(
                        "UPDATE logins SET until=? WHERE token=?",
                        (int(time.time()) + SESSION_DAYS * DAY, fingerprint(self.token())),
                    )
                return self.reply(200, {"ok": True}, cookie=self.cookie(self.token()))
            if action == "password":
                return self.reply(200, {"ok": True}, cookie=self.cookie(change_password(account, body)))
            if action == "oidclink" and oidc.ENABLED:
                # Like the e-mail address: a borrowed phone is not enough to add a way in
                check_current(account, body)
                url, browser = oidc_start(account)
                return self.reply(200, {"url": url}, cookie=self.oidc_cookie(browser))
            if action == "oidcunlink" and oidc.ENABLED:
                return self.reply(200, unlink_identity(account))
            if action == "claude" and CLAUDE:
                url = mcp.decide(account["id"], body)
                return self.reply(200, {"url": url}) if url else self.reply(410, {"error": "This request is too old"})
            if action == "claudeend":
                with write_lock, database() as db:
                    mcp.end(db, account["id"])
                return self.reply(200, {"ok": True})
            if action == "email":
                return self.reply(200, change_address(account, body))
            if action == "resend":
                return self.reply(200, send_again(account, body))
            if action == "messages":
                return self.reply(200, accept_messages(account, body))
            if action == "names":
                return self.reply(200, change_names(account, body))
            if action in ("invite", "access", "people", "answer"):
                return self.reply(200, share(account, action, body))
            if action == "save":
                return self.reply(200, save_shared(account, body))
            if action == "write" and account["admin"]:
                return self.reply(200, write_to(body))
            if action == "testmail" and account["admin"]:
                return self.reply(200, send_test(account, body))
            if action == "hide" and manages(account):
                return self.reply(200, hide(body))
            if action == "template" and manages(account):
                return self.reply(200, hide_template(account, body))
            if action == "exercise" and manages(account):
                return self.reply(200, change_provided("exercise", account, body))
            if action == "sessiontemplate" and manages(account):
                return self.reply(200, change_provided("session", account, body))
            if action == "shared" and manages(account):
                return self.reply(200, change_shared(account, body))
            if action == "level" and manages(account):
                return self.reply(200, change_level(account, body))
            if action == "sheet" and manages(account):
                return self.reply(200, change_sheet(account, body))
            if action == "goalstext" and manages(account):
                return self.reply(200, change_goals_text(account, body))
            if action in ("create", "link", "activate", "refuse", "deactivate", "reactivate", "promote", "demote", "appoint", "dismiss") and account["admin"]:
                return self.reply(200, manage(account, action, body))
            self.reply(403, {"error": "Request refused"})
        except Refused as error:
            self.reply(error.status, {"error": str(error)})
        except OverflowError:
            self.reply(507, {"error": "Too many items stored"})
        except (ValueError, RecursionError):
            self.reply(400, {"error": "Unreadable request"})
        except Exception as error:
            self.fail(error)

    def change_display(self, action, body):
        try:
            if len(body) > DISPLAY_BYTES:
                return self.reply(413, {"error": "Too large"})
            body = json.loads(body)
            if not isinstance(body, dict):
                raise ValueError
            self.reply(200, display_request(action, body, self.account() if ACCOUNTS and action == "send" else None))
        except Refused as error:
            self.reply(error.status, {"error": str(error)})
        except (ValueError, RecursionError):
            self.reply(400, {"error": "Unreadable request"})
        except Exception as error:
            self.fail(error)

    def after(self, work, body):
        """Finish a request that has already been answered."""
        try:
            work(body)
        except Exception as error:
            print(type(error).__name__, file=sys.stderr, flush=True)

    def do_PUT(self):
        body = self.read_body()
        if body is None:
            return
        target = re.fullmatch(r"/api/([a-z]+)/([a-z0-9-]{1,40})", urllib.parse.urlsplit(self.path).path)
        # A proposal of Claude can only be deleted
        refused = ACCOUNTS and self.command == "DELETE" and bool(target) and target[1] == "propositions"
        # Another website cannot set this header
        if self.headers.get("X-Apnea-Deck") != "1" or not target or target[1] not in KINDS and not refused:
            return self.reply(403, {"error": "Request refused"})
        try:
            owner = SHARED
            if ACCOUNTS:
                account = self.account()
                if not account:
                    return self.reply(401, SIGN_IN)
                owner = account["id"]
            # The phone says whose data it is sending: it must never land in another account
            if self.headers.get("X-Apnea-Deck-Account", "") != (str(owner) if ACCOUNTS else ""):
                return self.reply(409, {"error": "Another account is signed in"})
            item, public = None, False
            if self.command == "PUT":
                item = json.loads(body)
                if not isinstance(item, dict) or item.get("id") != target[2]:
                    raise ValueError
                # Only sessions are made public this way. What is shared with everyone has its own request: see change_shared
                public = bool(ACCOUNTS) and target[1] == "seances" and item.get("public") is True
            answer = {}
            if refused:
                with write_lock, database() as db:
                    mcp.remove(db, owner, target[2])
            else:
                answer = write(owner, target[1], target[2], item, public, self.headers.get("X-Apnea-Deck-Version"), self.headers.get("X-Apnea-Deck-Language"))
            self.reply(200, {"ok": True, **answer})
        except (ValueError, RecursionError):
            self.reply(400, {"error": "Unreadable request"})
        except OverflowError:
            self.reply(507, {"error": "Too many items stored"})
        except Exception as error:
            self.fail(error)

    do_DELETE = do_PUT


if __name__ == "__main__":
    # A typing mistake must not leave everything open to anyone
    if not ACCOUNTS and os.environ.get("APNEA_DECK_ACCOUNTS", "").strip().lower() not in ("", "0", "false", "no", "off"):
        sys.exit("APNEA_DECK_ACCOUNTS must be 1 or 0.")
    if REGISTRATION not in ("open", "approval", "closed"):
        sys.exit("APNEA_DECK_REGISTRATION must be open, approval or closed.")
    problem = mailer.check_settings(ACCOUNTS) or oidc.check_settings(ACCOUNTS)
    if problem:
        sys.exit(problem)
    if sys.argv[1:]:
        if len(sys.argv) != 3 or sys.argv[1] != "admin":
            sys.exit("Usage: server.py [admin NAME]")
        if not ACCOUNTS:
            sys.exit("Accounts are off. Set APNEA_DECK_ACCOUNTS=1 and restart first.")
    prepare_database()
    if sys.argv[1:]:
        create_admin(sys.argv[2])
        sys.exit()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("APNEA_DECK_PORT", "8000"))), Handler)
    server.daemon_threads = True
    print("Apnea Deck is listening on port", server.server_port, flush=True)
    if mcp.asked() and not CLAUDE:
        print("The connector for Claude stays off:", mcp.problem(ACCOUNTS), flush=True)
    mailer.start()
    erase_daily()
    server.serve_forever()
