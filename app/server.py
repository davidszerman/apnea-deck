"""Apnea Deck server: serves the page and stores sessions. Standard library and SQLite only."""
import json
import os
import re
import sqlite3
import sys
import threading
import urllib.parse
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"
DATABASE = Path(os.environ.get("APNEA_DECK_DATA", "/data")) / "apnea-deck.db"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}
# Kinds of items the page may store: sessions, exercise library, debriefs
KINDS = ("seances", "biblio", "bilans")
MAX_BYTES, MAX_ITEMS, REVISIONS = 200_000, 3000, 20
# Space-separated origins allowed to embed the app, for example a dashboard
FRAME_ANCESTORS = " ".join(["'self'", *os.environ.get("APNEA_DECK_FRAME_ANCESTORS", "").split()])
CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    f"object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors {FRAME_ANCESTORS}"
)
write_lock = threading.Lock()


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
  content TEXT, updated TEXT NOT NULL, UNIQUE(kind, id));
-- Previous versions, to recover from a mistake or a deletion
CREATE TABLE IF NOT EXISTS revisions(
  n INTEGER PRIMARY KEY, item INTEGER NOT NULL, content TEXT, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS revisions_item ON revisions(item);""")


def read_all():
    result = {kind: [] for kind in KINDS}
    deleted = []
    with database() as db:
        for kind, item_id, content in db.execute("SELECT kind, id, content FROM items ORDER BY n"):
            if content is None:
                deleted.append(f"{kind}/{item_id}")
            else:
                result[kind].append(json.loads(content))
    return {**result, "supprimes": deleted}


def write(kind, item_id, content):
    """Store an item. A content of None deletes it. The previous version is kept."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with write_lock, database() as db:
        previous = db.execute("SELECT n, content, updated FROM items WHERE kind=? AND id=?", (kind, item_id)).fetchone()
        if previous:
            if previous[1] == content:
                return
            db.execute("INSERT INTO revisions(item, content, updated) VALUES(?,?,?)", previous)
            db.execute(
                "DELETE FROM revisions WHERE item=? AND n NOT IN "
                "(SELECT n FROM revisions WHERE item=? ORDER BY n DESC LIMIT ?)",
                (previous[0], previous[0], REVISIONS),
            )
            db.execute("UPDATE items SET content=?, updated=? WHERE n=?", (content, now, previous[0]))
        elif content is not None:
            if db.execute("SELECT count(*) FROM items").fetchone()[0] >= MAX_ITEMS:
                raise OverflowError
            db.execute("INSERT INTO items(kind, id, content, updated) VALUES(?,?,?,?)", (kind, item_id, content, now))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ApneaDeck"
    sys_version = ""
    timeout = 60

    def log_message(self, *_):
        pass

    def reply(self, status, body, content_type="application/json; charset=utf-8"):
        is_json = not isinstance(body, bytes)
        if is_json:
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for name, value in (
            ("Content-Type", content_type),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store" if is_json else "no-cache"),
            ("Content-Security-Policy", CSP),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("X-Robots-Tag", "noindex"),
        ):
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def fail(self, error):
        path = urllib.parse.urlsplit(self.path).path
        print(self.command, path, type(error).__name__, error, file=sys.stderr, flush=True)
        self.reply(500, {"error": "Server error"})

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        try:
            if path == "/health":
                with database() as db:
                    db.execute("SELECT 1 FROM items")
                return self.reply(200, {"ok": True})
            if path == "/api":
                return self.reply(200, read_all())
            if path in FILES:
                name, content_type = FILES[path]
                return self.reply(200, (STATIC / name).read_bytes(), content_type)
            self.reply(404, {"error": "Not found"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            self.fail(error)

    do_HEAD = do_GET

    def do_PUT(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BYTES:
            self.close_connection = True
            return self.reply(413, {"error": "Too large"})
        body = self.rfile.read(length)
        target = re.fullmatch(r"/api/([a-z]+)/([a-z0-9-]{1,40})", urllib.parse.urlsplit(self.path).path)
        # Another website cannot set this header
        if self.headers.get("X-Apnea-Deck") != "1" or not target or target[1] not in KINDS:
            return self.reply(403, {"error": "Request refused"})
        try:
            content = None
            if self.command == "PUT":
                item = json.loads(body)
                if not isinstance(item, dict) or item.get("id") != target[2]:
                    raise ValueError
                content = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            write(target[1], target[2], content)
            self.reply(200, {"ok": True})
        except (ValueError, RecursionError):
            self.reply(400, {"error": "Unreadable request"})
        except OverflowError:
            self.reply(507, {"error": "Too many items stored"})
        except Exception as error:
            self.fail(error)

    do_DELETE = do_PUT


if __name__ == "__main__":
    prepare_database()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("APNEA_DECK_PORT", "8000"))), Handler)
    server.daemon_threads = True
    print("Apnea Deck is listening on port", server.server_port, flush=True)
    server.serve_forever()
