"""What Idlebeat keeps on this computer: accounts, the sessions it started, files from agents, caches.

Everything is in one private folder: ~/.local/state/idlebeat on Linux, Application Support on a Mac.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

if os.environ.get("IDLEBEAT_STATE"):   # a second copy for trying things out
    STATE = Path(os.environ["IDLEBEAT_STATE"])
elif sys.platform == "darwin":
    STATE = Path.home() / "Library/Application Support/Idlebeat"
else:
    STATE = Path.home() / ".local/state/idlebeat"
OLD_STATE = Path.home() / ".local/state/agent-manager"   # before the rename to Idlebeat (0.3.0)
LINK_TTL = 15 * 60
KEEP_RUNS = 300
RUN = ("name", "agent", "cwd", "session", "model", "effort", "title", "started", "ended")


def folder():
    if not STATE.exists() and OLD_STATE.is_dir() and STATE.parent == OLD_STATE.parent:
        OLD_STATE.rename(STATE)   # keep accounts and keys from 0.2.x
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    return STATE


class _Closing(sqlite3.Connection):
    """`with database() as db:` commits (or rolls back) and then closes the file.

    sqlite3's own context manager only commits, so every request used to leave one file open; after
    ~1000 the server hit the open-file limit and every call (MCP included) failed."""

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def database():
    db = sqlite3.connect(folder() / "accounts.db", factory=_Closing)
    db.execute("CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, role TEXT, digest TEXT UNIQUE)")
    db.execute("CREATE TABLE IF NOT EXISTS managed (name TEXT PRIMARY KEY)")
    db.execute("CREATE TABLE IF NOT EXISTS forks (name TEXT PRIMARY KEY, session TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS inbox (id TEXT PRIMARY KEY, kind TEXT, name TEXT, size INTEGER, mime TEXT,"
               " note TEXT, source TEXT, sender TEXT, created REAL, seen INTEGER DEFAULT 0)")
    # Every session Idlebeat started. `session` is the CLI's own conversation, when it reopened one.
    db.execute("CREATE TABLE IF NOT EXISTS runs (name TEXT PRIMARY KEY, agent TEXT, cwd TEXT, session TEXT, model TEXT,"
               " effort TEXT, title TEXT, started REAL, ended REAL DEFAULT 0)")
    db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    return db


def setting(key, value=None):
    """Read a setting, or write it when a value is given."""
    with database() as db:
        if value is not None:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))
            return value
        found = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return found[0] if found else ""


# ---------------------------------------------------------------- sessions Idlebeat started

def runs(agent=""):
    with database() as db:
        found = db.execute("SELECT " + ",".join(RUN) + " FROM runs" + (" WHERE agent=?" if agent else "") + " ORDER BY started DESC",
                           (agent,) if agent else ()).fetchall()
    return [dict(zip(RUN, r)) for r in found]


def run(name):
    with database() as db:
        found = db.execute("SELECT " + ",".join(RUN) + " FROM runs WHERE name=?", (name,)).fetchone()
    return dict(zip(RUN, found)) if found else None


def note_run(db, name, agent, cwd, session="", model="", effort="", title=""):
    db.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?,0)", (name, agent, cwd, session, model, effort, title[:400], time.time()))
    for (old,) in db.execute("SELECT name FROM runs ORDER BY started DESC LIMIT -1 OFFSET ?", (KEEP_RUNS,)).fetchall():
        db.execute("DELETE FROM runs WHERE name=?", (old,))
        try:
            screen_file(old).unlink()
        except OSError:
            pass


def screen_file(name):
    """Where the last terminal contents of a session are kept, for CLIs whose own files Idlebeat can't read."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", name or "") or name.startswith("."):
        return Path(os.devnull)
    return STATE / "screens" / (name + ".txt")


# ---------------------------------------------------------------- small files

def read_json(name):
    try:
        return json.loads((STATE / name).read_text())
    except (OSError, ValueError):
        return None


def write_json(name, value):
    """Whole or not at all, and only readable by this account."""
    handle, temporary = tempfile.mkstemp(dir=str(folder()), prefix="." + name)
    try:
        with os.fdopen(handle, "w") as f:
            json.dump(value, f)
        os.replace(temporary, STATE / name)
    except BaseException:
        os.unlink(temporary)
        raise


# ---------------------------------------------------------------- keys and links

def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def secret():
    path = STATE / "link.key"
    try:
        return path.read_bytes()
    except FileNotFoundError:
        folder()
        key = secrets.token_bytes(32)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
        return key


def sign(kind, ident, expires):
    msg = "%s/%s/%d" % (kind, ident, expires)
    return hmac.new(secret(), msg.encode(), hashlib.sha256).hexdigest()[:32]


def link(kind, ident, name):
    """A short-lived download link that needs no header, so the Mac and phone apps can hand it to the browser."""
    expires = int(time.time()) + LINK_TTL
    return "/dl/%s/%s/%d/%s/%s" % (kind, ident, expires, sign(kind, ident, expires), urllib.parse.quote(name))
