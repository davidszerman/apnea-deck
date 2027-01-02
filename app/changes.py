"""Log of the changes to the content shared with everyone: who, when, and the text before and after.
Nothing here changes or erases an entry, except its age."""
import json
import zlib
from collections import Counter
from datetime import datetime, timezone

import mcp

# "before" and "after" are compressed: a template can be long. "safety" holds the safety instructions that changed, if any.
TABLES = """
-- Changes to the shared content, kept for 12 months
CREATE TABLE IF NOT EXISTS changes(
  n INTEGER PRIMARY KEY AUTOINCREMENT, saved TEXT NOT NULL, name TEXT NOT NULL, action TEXT NOT NULL, kind TEXT NOT NULL,
  title TEXT NOT NULL, safety TEXT, before BLOB, after BLOB);"""
PAGE = 30
PROVIDED_TABLES = {"biblio": ("provided_exercises", "exercises"), "modeles": ("provided_sessions", "sessions")}
LANGUAGES = ("fr", "en")


def pack(content):
    return None if content is None else zlib.compress(json.dumps(content, ensure_ascii=False).encode())


def unpack(blob):
    return None if blob is None else json.loads(zlib.decompress(blob))


def provided(kind, key, value):
    """What the page provides, or None."""
    found = next((x for x in mcp.provided()[kind] if x[key] == value), None)
    return found and {k: v for k, v in found.items() if k != key}


def current(db, kind, item_id=None, owner=None):
    """What everyone sees now, or None. owner: the one of the content added to the provided one."""
    if kind == "secu":
        changed = {language: json.loads(content) for language, content in db.execute("SELECT * FROM sheet_texts")}
        return {language: {**provided("sheet", "language", language), **changed.get(language, {})} for language in LANGUAGES}
    if kind == "avis":
        changed = dict(db.execute("SELECT * FROM goals_texts").fetchall())
        return {language: changed.get(language, provided("goalsText", "language", language)["text"]) for language in LANGUAGES}
    if kind == "niveaux":
        row = db.execute("SELECT content FROM levels WHERE code=?", (item_id,)).fetchone()
        return json.loads(row[0]) if row else provided("levels", "code", item_id)
    row = db.execute("SELECT content FROM items WHERE owner=? AND kind=? AND id=?", (owner, kind, item_id)).fetchone()
    if row:
        return json.loads(row[0]) if row[0] else None
    if kind not in PROVIDED_TABLES:
        return provided("cycles", "id", item_id)
    table, name = PROVIDED_TABLES[kind]
    content, deleted = db.execute(f"SELECT content, deleted FROM {table} WHERE id=?", (item_id,)).fetchone() or (None, 0)
    if deleted:
        return None
    return {k: v for k, v in json.loads(content).items() if k != "base"} if content else provided(name, "id", item_id)


def words(item, language):
    """The words of an item in this language: those of the other one when it has none."""
    if "fr" not in item:
        return item
    other = item["en" if language == "fr" else "fr"]
    return {**item, **{key: value or other.get(key) for key, value in item[language].items()}}


def instructions(lines):
    return [line.strip().lstrip("!").strip() for line in lines or [] if isinstance(line, str) and line.strip().startswith("!")]


def safety_lines(kind, content, language):
    """The safety instructions, as [where, text]. "@" comes before a field of the safety page, or "avis", the text under the goals."""
    if not content:
        return []
    if kind == "secu":
        return [[f"@{field}", line] for field, lines in content[language].items() for line in lines]
    if kind == "avis":
        return [["@avis", content[language]]] if content[language] else []
    if kind == "biblio":
        name = words(content, language).get("nom") or ""
        lines = instructions(content[language]["lignes"] if "fr" in content else content.get("lignes"))
        if not lines and "fr" in content:
            lines = instructions(content["en" if language == "fr" else "fr"]["lignes"])
        return [[name, line] for line in lines]
    if kind == "modeles":
        found = [line for exercise in content.get("ex") or [] for line in safety_lines("biblio", exercise, language)]
        found += [[f"@{field}", line] for field, lines in (content.get("secu") or {}).items() for line in lines]
        return found + ([["@avis", content["avis"]]] if content.get("avis") else [])
    if kind == "cyclesmodeles":
        return [[where if where[:1] == "@" else f"{session.get('titre') or ''}, {where}", line]
                for session in content.get("seances") or [] for where, line in safety_lines("modeles", session, language)]
    return []


def safety_changes(kind, before, after):
    """{language: [removed, added]}. "" when there is only one language. An instruction that only moved has not changed."""
    content, result = before or after or {}, {}
    for language in LANGUAGES if "fr" in content else ("",):
        old, new = (Counter(map(tuple, safety_lines(kind, x, language))) for x in (before, after))
        if old != new:
            result[language] = [[list(line) for line in (a - b).elements()] for a, b in ((old, new), (new, old))]
    return result


def title(kind, content, item_id):
    content = content or {}
    if kind in ("secu", "avis"):
        return {}
    if kind == "niveaux":
        return {"": " ".join(filter(None, [item_id, content.get("nom")]))}
    key = "nom" if kind == "biblio" else "titre"
    if "fr" in content:
        return {language: words(content, language).get(key) or "" for language in LANGUAGES}
    return {"": content.get(key) or item_id}


def same(a, b):
    """An empty theme, or no timer, is the same as none."""
    plain = lambda x: x and {k: v for k, v in x.items() if v not in (None, "") or k in LANGUAGES}
    return plain(a) == plain(b)


def note(db, name, action, kind, before, after, item_id=None):
    """Written in the transaction of the change: both are kept, or neither. Nothing when nothing changed."""
    if action in ("hide", "show"):
        # Its text is the same before and after
        safety, before = None, None
    elif same(before, after):
        return
    else:
        safety = safety_changes(kind, before, after)
    db.execute(
        "INSERT INTO changes(saved, name, action, kind, title, safety, before, after) VALUES(?,?,?,?,?,?,?,?)",
        (now().isoformat(timespec="seconds"), name, action, kind, json.dumps(title(kind, after or before, item_id), ensure_ascii=False),
         json.dumps(safety, ensure_ascii=False) if safety else None, pack(before), pack(after)))


def now():
    return datetime.now(timezone.utc)


def erase_old(db):
    """Entries are kept for 12 months."""
    today = now()
    try:
        limit = today.replace(year=today.year - 1)
    except ValueError:  # 29 February
        limit = today.replace(year=today.year - 1, day=28)
    db.execute("DELETE FROM changes WHERE saved<?", (limit.isoformat(timespec="seconds"),))


def read_page(db, before=None, safety=False):
    """The most recent entries first, without their texts."""
    rows = db.execute(
        "SELECT n, saved, name, action, kind, title, safety IS NOT NULL FROM changes WHERE (? IS NULL OR n<?) AND (NOT ? OR safety IS NOT NULL) "
        "ORDER BY n DESC LIMIT ?", (before, before, safety, PAGE + 1)).fetchall()
    return {"more": len(rows) > PAGE, "items": [
        {"n": n, "saved": saved, "by": name, "action": action, "kind": kind, "title": json.loads(words), "safety": bool(flag)}
        for n, saved, name, action, kind, words, flag in rows[:PAGE]]}


def read_one(db, n):
    row = db.execute("SELECT kind, safety, before, after FROM changes WHERE n=?", (n,)).fetchone()
    return row and {"n": n, "kind": row[0], "safety": json.loads(row[1] or "{}"), "before": unpack(row[2]), "after": unpack(row[3])}
