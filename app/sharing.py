"""Sessions shared by their creator with the accounts they choose."""
import json
import re
import secrets
import unicodedata
from datetime import date, datetime, timezone

TABLES = """
-- A session shared with an account. state: 0 invited, 1 accepted, 2 refused. "ref" names it in the requests.
-- "typed" is what the creator wrote, a username or, with by_address=1, an e-mail address. It is erased once the person answers.
CREATE TABLE IF NOT EXISTS shares(
  n INTEGER PRIMARY KEY, ref TEXT NOT NULL UNIQUE, session INTEGER NOT NULL, account INTEGER NOT NULL, edit INTEGER NOT NULL,
  state INTEGER NOT NULL DEFAULT 0, typed TEXT, by_address INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS shares_session ON shares(session);
CREATE INDEX IF NOT EXISTS shares_account ON shares(account);
-- Sessions that someone else than their creator has changed at least once: who changed them last, and when
CREATE TABLE IF NOT EXISTS session_edits(session INTEGER PRIMARY KEY, account INTEGER NOT NULL, changed TEXT NOT NULL);
-- Invitations tried today by each account
CREATE TABLE IF NOT EXISTS share_tries(account INTEGER PRIMARY KEY, day TEXT NOT NULL, total INTEGER NOT NULL);"""
PEOPLE, TRIES = 10, 20
RECEIVED_BYTES = 2_000_000
INVITED, ACCEPTED, REFUSED = 0, 1, 2
# What only concerns the creator: the done status, what was carried over from a debrief, and whether the session is public
OWN = ("faite", "repris", "public", "commun", "issu")


class Refused(Exception):
    """An account request that is answered with this HTTP status."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def common_part(item):
    """A session as the other person sees it."""
    item = {k: v for k, v in item.items() if k not in OWN}
    if isinstance(item.get("ex"), list):
        item["ex"] = [{k: v for k, v in e.items() if k != "issu"} if isinstance(e, dict) else e for e in item["ex"]]
    return item


def own_part(item):
    return {k: v for k, v in item.items() if k in OWN}


# ---------- who has access ----------
def find_session(db, owner, item_id):
    row = db.execute("SELECT n FROM items WHERE owner=? AND kind='seances' AND id=? AND content IS NOT NULL", (owner, item_id)).fetchone()
    if not row:
        raise Refused(404, "No such session")
    return row[0]


def find_person(db, account, who, addresses):
    """(account, whether it was found by address), or the Refused to answer. Only an exact username, or a confirmed address, of an active account."""
    who = who.strip().lower()
    by_address = "@" in who
    if by_address and not addresses:
        found = []
    elif by_address:
        found = [n for n, address in db.execute(
            "SELECT a.n, e.address FROM accounts a JOIN emails e ON e.account=a.n WHERE a.active=1 AND e.address IS NOT NULL") if address.lower() == who]
    else:
        found = [row[0] for row in db.execute("SELECT n FROM accounts WHERE active=1 AND name=?", (who,))]
    if not found:
        return Refused(404, "No such account")
    if len(found) > 1:
        return Refused(409, "Several accounts")
    return Refused(409, "Own account") if found[0] == account else (found[0], by_address)


def invite(db, account, item_id, who, edit, addresses):
    """Returns None, or the Refused to answer: it is not raised, so that the try is counted."""
    session, day = find_session(db, account, item_id), now()[:10]
    db.execute("INSERT INTO share_tries VALUES(?,?,0) ON CONFLICT DO UPDATE SET day=excluded.day, total=0 WHERE day!=excluded.day", (account, day))
    if not db.execute("UPDATE share_tries SET total=total+1 WHERE account=? AND total<?", (account, TRIES)).rowcount:
        return Refused(429, "Too many tries")
    found = find_person(db, account, who, addresses)
    if isinstance(found, Refused):
        return found
    person, by_address = found
    for state, address_known in db.execute("SELECT state, by_address FROM shares WHERE session=? AND account=?", (session, person)):
        # An answer about this person must not tell that a username and an address belong together, unless they accepted by address.
        # Otherwise the invitation is stored like any other, and "invitations" does not show it twice.
        if address_known == by_address or state == ACCEPTED and not by_address:
            return Refused(409, "Refused before" if state == REFUSED else "Already invited")
    if db.execute("SELECT count(*) FROM shares WHERE session=? AND state!=?", (session, REFUSED)).fetchone()[0] >= PEOPLE:
        return Refused(409, "Too many people")
    db.execute("INSERT INTO shares(ref, session, account, edit, typed, by_address) VALUES(?,?,?,?,?,?)",
               (secrets.token_hex(8), session, person, edit, who.strip(), by_address))


def change_access(db, account, item_id, ref, edit):
    """The creator changes the right of a person. None removes the access."""
    session = find_session(db, account, item_id)
    if edit is None:
        changed = db.execute("DELETE FROM shares WHERE ref=? AND session=? AND state!=?", (ref, session, REFUSED))
    else:
        changed = db.execute("UPDATE shares SET edit=? WHERE ref=? AND session=? AND state!=?", (edit, ref, session, REFUSED))
    if not changed.rowcount:
        raise Refused(404, "No such access")


def answer(db, account, ref, accepted):
    """The invited person accepts or refuses. Once accepted, False gives the access back."""
    row = db.execute(
        "SELECT s.n, s.state FROM shares s JOIN items i ON i.n=s.session JOIN accounts a ON a.n=i.owner "
        "WHERE s.ref=? AND s.account=? AND s.state!=? AND a.active=1 AND i.content IS NOT NULL", (ref, account, REFUSED)).fetchone()
    if not row:
        raise Refused(404, "No such invitation")
    if row[1] == ACCEPTED:
        if not accepted:
            db.execute("DELETE FROM shares WHERE n=?", (row[0],))
        return
    db.execute("UPDATE shares SET state=?, typed=NULL WHERE n=?", (ACCEPTED if accepted else REFUSED, row[0]))


def end(db, owner, item_id):
    """The session is deleted. If it is restored, it is private, and who refused it is still not asked again."""
    session = "(SELECT n FROM items WHERE owner=? AND kind='seances' AND id=?)"
    db.execute(f"DELETE FROM shares WHERE state!={REFUSED} AND session={session}", (owner, item_id))
    db.execute(f"DELETE FROM session_edits WHERE session={session}", (owner, item_id))


def describe(db, owner):
    """For the creator: {session: {people, last}}. An invitation only shows what they typed."""
    result = {}
    for item_id, ref, edit, state, typed, name in db.execute(
        "SELECT i.id, s.ref, s.edit, s.state, s.typed, a.name FROM shares s JOIN items i ON i.n=s.session JOIN accounts a ON a.n=s.account "
        f"WHERE i.owner=? AND i.content IS NOT NULL AND s.state!={REFUSED} ORDER BY s.n", (owner,)):
        result.setdefault(item_id, {"people": []})["people"].append(
            {"ref": ref, "edit": bool(edit), **({"name": name} if state == ACCEPTED else {"typed": typed})})
    for item_id, name, changed, by in db.execute(
        "SELECT i.id, a.name, e.changed, e.account FROM session_edits e JOIN items i ON i.n=e.session JOIN accounts a ON a.n=e.account "
        "WHERE i.owner=? AND i.content IS NOT NULL", (owner,)):
        shared = result.setdefault(item_id, {"people": []})
        if by != owner:
            shared["last"] = {"by": name, "changed": changed}
    return result


def watched(db, owner):
    """The sessions whose version the phone of their creator must know."""
    return {row[0] for row in db.execute(
        "SELECT i.n FROM items i WHERE i.owner=? AND (i.n IN (SELECT session FROM shares) OR i.n IN (SELECT session FROM session_edits))", (owner,))}


def received(db, account, version_of):
    """The sessions this account has accepted."""
    result, size = [], 0
    for ref, name, edit, content in db.execute(
        "SELECT s.ref, a.name, s.edit, i.content FROM shares s JOIN items i ON i.n=s.session JOIN accounts a ON a.n=i.owner "
        f"WHERE s.account=? AND s.state={ACCEPTED} AND a.active=1 AND i.content IS NOT NULL ORDER BY s.n DESC", (account,)):
        size += len(content.encode())
        if size > RECEIVED_BYTES:
            break
        result.append({"ref": ref, "by": name, "edit": bool(edit), "v": version_of(content), "session": common_part(json.loads(content))})
    return result


def invitations(db, account):
    """Only the creator and the title, until the person accepts. Someone invited twice to a session sees it once, and never after an answer."""
    rows = db.execute(
        "SELECT s.ref, a.name, s.edit, i.content FROM shares s JOIN items i ON i.n=s.session JOIN accounts a ON a.n=i.owner "
        "WHERE s.account=? AND a.active=1 AND i.content IS NOT NULL "
        f"AND s.n=(SELECT min(x.n) FROM shares x WHERE x.session=s.session AND x.account=s.account) AND s.state={INVITED} "
        f"AND NOT EXISTS(SELECT 1 FROM shares x WHERE x.session=s.session AND x.account=s.account AND x.state!={INVITED}) ORDER BY s.n LIMIT 100", (account,))
    return [{"ref": ref, "by": name, "edit": bool(edit), "title": str(json.loads(content).get("titre") or "")[:200]} for ref, name, edit, content in rows]


def find_editable(db, account, ref):
    """(session, creator, identifier, content, public) of a session this account can change."""
    row = db.execute(
        "SELECT i.n, i.owner, i.id, i.content, i.public FROM shares s JOIN items i ON i.n=s.session JOIN accounts a ON a.n=i.owner "
        f"WHERE s.ref=? AND s.account=? AND s.state={ACCEPTED} AND s.edit=1 AND a.active=1 AND i.content IS NOT NULL", (ref, account)).fetchone()
    if not row:
        raise Refused(403, "Request refused")
    return row


def note_edit(db, session, account):
    db.execute("INSERT OR REPLACE INTO session_edits VALUES(?,?,?)", (session, account, now()))


def merge(old, new):
    """The session changed by someone else, with what only concerns its creator."""
    links = {e.get("id"): e["issu"] for e in old.get("ex") or [] if isinstance(e, dict) and "issu" in e}
    exercises = [{**e, **({"issu": links[e["id"]]} if e["id"] in links else {})} for e in new["ex"]]
    return {**new, "ex": exercises, "id": old["id"], **own_part(old)}


# ---------- what the other person may write ----------
# The creator's phone trusts its own sessions, so what someone else sends is checked as strictly as the page does (CONTROLE)
def whole(value, lowest, highest):
    if type(value) is not int or not lowest <= value <= highest:
        raise ValueError
    return value


def words(value, longest):
    if not isinstance(value, str) or len(value) > longest or any(unicodedata.category(c) == "Cs" for c in value):
        raise ValueError
    return value


def several(value, most, read):
    if not isinstance(value, list) or len(value) > most:
        raise ValueError
    return [read(x) for x in value]


def duration(value):
    return whole(value, 1, 36000)


def read_timer(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError
    kind = value.get("t")
    signal = {"sig": duration(value["sig"])} if value.get("sig") else {}
    ready = {"avant": whole(value["avant"], 1, 600)} if value.get("avant") else {}
    if kind == "pause":
        return {"t": kind, "dur": duration(value.get("dur"))}
    if kind == "libre":
        return {"t": kind, **signal, **ready}
    if kind == "departs":
        return {"t": kind, "n": whole(value.get("n"), 1, 50), "dur": duration(value.get("dur")), "recup": whole(value.get("recup") or 0, 0, 36000), **ready}
    durations = lambda key: several(value.get(key) or [], 50, duration)
    breaths = lambda: several(value.get("insp") or [], 50, lambda x: whole(x, 1, 10))
    if kind == "distances":
        n, distances = whole(value.get("n"), 1, 50), several(value.get("dists"), 50, lambda x: whole(x, 1, 500))
        key = "insp" if value.get("insp") else "inter"
        between = breaths() if key == "insp" else durations("inter")
        if not distances or n > 1 and not between:
            raise ValueError
        return {"t": kind, "n": n, "dists": distances, key: between, **({"ecart": duration(value["ecart"])} if value.get("ecart") else {}), **ready}
    if kind == "inspirations":
        timer = {"t": kind, "n": whole(value.get("n"), 2, 50), "durs": durations("durs"), "insp": breaths(), **signal, **ready}
        if not timer["durs"] or not timer["insp"]:
            raise ValueError
        return timer
    if kind != "series":
        raise ValueError
    timer = {"t": kind, "n": whole(value.get("n"), 1, 50), "durs": durations("durs"), "repos": durations("repos"), "bin": bool(value.get("bin")), **signal, **ready}
    if not timer["durs"] or timer["n"] > 1 and not timer["repos"]:
        raise ValueError
    return timer


def read_exercise(value):
    if not isinstance(value, dict):
        raise ValueError
    clean = {"id": words(value.get("id"), 40), "nom": words(value.get("nom"), 4000), "cat": words(value.get("cat"), 40), "min": whole(value.get("min"), 1, 600)}
    if value.get("mep") is not None:
        clean["mep"] = whole(value["mep"], 0, 30)
    return {**clean, "lignes": several(value.get("lignes"), 2000, lambda x: words(x, 20000)), "ch": read_timer(value.get("ch"))}


def read_hour(value):
    if not isinstance(value, str) or not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError
    return value


def read_session(value):
    """A session with only the expected fields."""
    if not isinstance(value, dict) or value.get("disc") not in ("statique", "dynamique"):
        raise ValueError
    clean = {"id": "", "titre": words(value.get("titre"), 4000), "disc": value["disc"], "enc": words(value.get("enc") or "", 60),
             "note": words(value.get("note") or "", 20000), "debut": read_hour(value.get("debut")), "fin": read_hour(value.get("fin"))}
    if value.get("net") == 1:
        clean["net"] = 1
    for key, lowest, highest in (("nageurs", 1, 100), ("couloirs", 1, 20), ("t25", 5, 300), ("prep", 0, 30)):
        if value.get(key) is not None:
            clean[key] = whole(value[key], lowest, highest)
    if value.get("niv"):
        clean["niv"] = several(value["niv"], 50, lambda x: words(x, 8))
        if not all(re.fullmatch(r"[A-Z0-9]{2,8}", code) for code in clean["niv"]):
            raise ValueError
    if value.get("date"):
        if not re.fullmatch(r"20\d\d-\d\d-\d\d", words(value["date"], 10), re.ASCII):
            raise ValueError
        clean["date"] = date.fromisoformat(value["date"]).isoformat()
    voice = value.get("voix")
    if voice is not None:
        if not isinstance(voice, dict):
            raise ValueError
        clean["voix"] = {"departs": voice.get("departs") is True, "reste": several(voice.get("reste") or [], 20, lambda x: whole(x, 1, 36000)),
                         "derniere": voice.get("derniere") is True, "statique": voice.get("statique") is True}
    if value.get("bips") in (5, 10):
        clean["bips"] = int(value["bips"])
    if value.get("secu") is not None:
        fields = value["secu"]
        if not isinstance(fields, dict) or set(fields) - {"prerequis", "avant", "pendant", "sortie", "probleme", "aCote", "notes"}:
            raise ValueError
        clean["secu"] = {key: several(lines, 1000, lambda x: words(x, 1000)) for key, lines in fields.items()}
    if value.get("avis") is not None:
        clean["avis"] = words(value["avis"], 200)
    clean["ex"] = several(value.get("ex"), 500, read_exercise)
    if not clean["ex"]:
        raise ValueError
    return clean
