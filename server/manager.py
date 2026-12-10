#!/usr/bin/env python3
import argparse
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import conversation
import events
from discovery import TOOLS, installed, inventory, linux, output

VERSION = "0.5.0"
STATE = Path.home() / ".local/state/idlebeat"
OLD_STATE = Path.home() / ".local/state/agent-manager"   # before the rename to Idlebeat (0.3.0)
WEB = Path(__file__).resolve().parents[1] / "web"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/icon.svg": ("icon.svg", "image/svg+xml")}
ROLES = ("viewer", "operator", "agent")   # agent: only the MCP endpoint (send files and notes to the app)
MAX_FILE = 200 << 20
LINK_TTL = 15 * 60
KEYS = {"enter": "Enter", "esc": "Escape", "up": "Up", "down": "Down", "left": "Left", "right": "Right", "tab": "Tab",
        "shift-tab": "BTab", "ctrl-c": "C-c", "1": "1", "2": "2", "3": "3", "y": "y", "n": "n"}
INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp", "text/plain", "application/pdf"}


def database():
    if not STATE.exists() and OLD_STATE.is_dir() and STATE.parent == OLD_STATE.parent:
        OLD_STATE.rename(STATE)   # keep accounts and keys from 0.2.x
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(STATE / "accounts.db")
    db.execute("CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, role TEXT, digest TEXT UNIQUE)")
    db.execute("CREATE TABLE IF NOT EXISTS managed (name TEXT PRIMARY KEY)")
    db.execute("CREATE TABLE IF NOT EXISTS forks (name TEXT PRIMARY KEY, session TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS inbox (id TEXT PRIMARY KEY, kind TEXT, name TEXT, size INTEGER, mime TEXT,"
               " note TEXT, source TEXT, sender TEXT, created REAL, seen INTEGER DEFAULT 0)")
    return db


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def secret():
    path = STATE / "link.key"
    try:
        return path.read_bytes()
    except FileNotFoundError:
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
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


def tmux(*args):
    return output("tmux", *args)


def launch_folder(value):
    """Where a new session starts: ~/Desktop by default (agents on the PC are sandboxed to it)."""
    home = Path.home().resolve()
    if value in (None, ""):
        desktop = home / "Desktop"
        return desktop if desktop.is_dir() else home
    if not isinstance(value, str) or len(value) > 1024:
        return None
    folder = Path(os.path.expanduser(value.strip()))
    if not folder.is_absolute():
        return None
    folder = folder.resolve()
    if not folder.is_dir() or (folder != home and home not in folder.parents):
        return None
    return folder


def command_for(tool, prompt="", resume=""):
    """argv for a new interactive session, optionally with a first prompt or forked from another session."""
    exe = shutil.which(tool)
    argv = [exe]
    if resume:
        argv += {"claude": ["--resume", resume, "--fork-session"], "codex": ["fork", resume]}[tool]
    if prompt:
        argv += [prompt] if tool in ("claude", "codex") else ["-i", prompt]
    return " ".join(shlex.quote(a) for a in argv)


def start(db, tool, folder, prompt="", resume=""):
    name = tool + "-" + secrets.token_hex(3)
    tmux("new-session", "-d", "-s", name, "-c", str(folder), command_for(tool, prompt, resume))
    db.execute("INSERT INTO managed VALUES (?)", (name,))
    return name


def rows():
    found = inventory(linux())
    panes = {}
    result = subprocess.run(["tmux", "list-panes", "-a", "-F", "#{pane_tty}\t#{session_name}"],
                            capture_output=True, text=True, timeout=5)
    for line in result.stdout.splitlines():
        tty, _, name = line.partition("\t")
        panes[tty] = name
    live = set(panes.values())
    with database() as db:
        owned = {r[0] for r in db.execute("SELECT name FROM managed")}
        # Sessions that ended on their own are forgotten, so their names are never reused by mistake.
        if result.returncode in (0, 1):
            for name in owned - live:
                db.execute("DELETE FROM managed WHERE name=?", (name,))
                db.execute("DELETE FROM forks WHERE name=?", (name,))
    for row in found:
        row["tmux"] = panes.get(row["terminal"], "")
        row["managed"] = row["tmux"] in owned
        if row["tmux"]:
            row["where"] = "tmux"
    return found


def find(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    return next((r for r in rows() if r["pid"] == pid), None)


def inbox(unseen_only=False):
    with database() as db:
        query = "SELECT id,kind,name,size,mime,note,source,sender,created,seen FROM inbox"
        items = db.execute(query + (" WHERE seen=0" if unseen_only else "") + " ORDER BY created DESC LIMIT 200").fetchall()
    keys = ("id", "kind", "name", "size", "mime", "note", "source", "sender", "created", "seen")
    out = [dict(zip(keys, i)) for i in items]
    for item in out:
        item["seen"] = bool(item["seen"])
        if item["kind"] == "file":
            item["url"] = link("file", item["id"], item["name"])
    return out


def claude_status(row):
    """Claude Code's own view of a session: busy, idle, or waiting for the user. None for the other CLIs."""
    if row.get("provider") != "claude":
        return None
    state = conversation.claude_state(row)
    return (state or {}).get("status") or None


def claude_stamp(row):
    return (conversation.claude_state(row) or {}).get("statusUpdatedAt")


def turn_detail(row):
    """The last reply and any usage-limit message, for a notification when a turn ends."""
    convo = conversation.read(row)
    replies = [m for m in convo.get("messages", []) if m.get("role") == "agent" and m.get("text")]
    last = replies[-1] if replies else {}
    return dict(text=last.get("text", "")[:600], at=last.get("at") or 0, limit=convo.get("limit") or "",
                title=convo.get("title") or "")


def watch(interval=5):
    """Scan the sessions in the background and record what changed (see events.py)."""
    watcher = events.Watcher(status=claude_status, detail=turn_detail, stamp=claude_stamp)
    while True:
        try:
            watcher.observe(rows())
        except Exception as e:   # never let one bad scan stop the feed
            print("watch: %s" % e, file=sys.stderr)
        time.sleep(interval)


def dashboard(account):
    found = rows()
    operator = account[1] == "operator"
    for row in found:
        status = claude_status(row)
        if status:
            row["status"] = status
    if operator:
        for row in found:
            row.update(conversation.glance(row))
    unseen = inbox(True) if operator else []
    return dict(host=socket.gethostname(), account=account[0], role=account[1], os="linux", home=str(Path.home()),
                tools=installed(), sessions=found, version=VERSION,
                inbox=dict(unseen=len(unseen), newest=unseen[0] if unseen else None))


# ------------------------------------------------------------------ files the agents send (MCP)

def sendable(value):
    """Resolve a path an agent asks to send. Hidden folders in home (keys, tokens, configs) are never sent, and
    on a PC with agent-jail only what sandboxed agents can see anyway: ~/Desktop and the folders granted to them."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Give the absolute path of the file or folder.")
    path = Path(os.path.expanduser(value.strip()))
    if not path.is_absolute():
        raise ValueError("Give an absolute path, for example " + str(Path.home() / "Desktop/report.pdf"))
    home = Path.home().resolve()
    lexical = Path(os.path.normpath(path))
    if home in lexical.parents and lexical.relative_to(home).parts[0].startswith("."):
        raise ValueError("Files in hidden folders of the home folder (keys, tokens, settings) can't be sent.")
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError("No such file: " + value)
    if home not in real.parents:
        raise ValueError("Only files inside the home folder can be sent.")
    if real.relative_to(home).parts[0].startswith("."):
        raise ValueError("Files in hidden folders of the home folder (keys, tokens, settings) can't be sent.")
    jail = Path.home() / ".local/share/agent-jail"
    if jail.is_dir():
        roots = [home / "Desktop"]
        try:
            for line in (Path.home() / ".config/agent-jail/allow").read_text().splitlines():
                words = line.split()
                if words and not line.lstrip().startswith("#"):
                    roots.append(Path(os.path.expanduser(words[0])).resolve())
        except OSError:
            pass
        if not any(real == r or r in real.parents for r in roots):
            raise ValueError("That path is outside what agents can see here (~/Desktop and granted folders).")
    if not (real.is_file() or real.is_dir()):
        raise ValueError("Only regular files and folders can be sent.")
    return real


def store(real, note, sender):
    ident = secrets.token_hex(8)
    folder = STATE / "inbox" / ident
    folder.mkdir(mode=0o700, parents=True)
    try:
        if real.is_dir():
            name = real.name + ".zip"
            total, count = 0, 0
            with zipfile.ZipFile(folder / name, "w", zipfile.ZIP_DEFLATED) as z:
                for root, dirs, files in os.walk(real):
                    dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__", ".venv", "build", ".dart_tool")]
                    for f in files:
                        p = Path(root, f)
                        if p.is_symlink() or not p.is_file():
                            continue
                        total += p.stat().st_size
                        count += 1
                        if total > MAX_FILE or count > 20000:
                            raise ValueError("That folder is too big to send (over 200 MB).")
                        z.write(p, p.relative_to(real.parent))
        else:
            if real.stat().st_size > MAX_FILE:
                raise ValueError("That file is too big to send (over 200 MB).")
            name = real.name
            shutil.copyfile(real, folder / name)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    size = (folder / name).stat().st_size
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    with database() as db:
        db.execute("INSERT INTO inbox VALUES (?,?,?,?,?,?,?,?,?,0)",
                   (ident, "file", name, size, mime, (note or "")[:500], str(real), sender, time.time()))
    return ident, name, size


MCP_TOOLS = [
    dict(name="send_file", description=(
        "Send a file, or a folder as a zip, from this computer to the user's Idlebeat app, where they can preview "
        "and download it on their phone or Mac. Use it whenever the user asks you to send, share or give them a "
        "file. Give the absolute path. Files up to 200 MB; hidden folders in the home folder can't be sent."),
         inputSchema=dict(type="object", required=["path"], properties=dict(
             path=dict(type="string", description="Absolute path of the file or folder to send"),
             note=dict(type="string", description="One line telling the user what it is")))),
    dict(name="send_note", description=(
        "Show a short message in the user's Idlebeat app inbox: for example that a long task finished, or that "
        "you're waiting for their answer."),
         inputSchema=dict(type="object", required=["text"], properties=dict(
             text=dict(type="string", description="The message, one or two sentences")))),
]


def mcp_call(message, sender):
    method, params, ident = message.get("method"), message.get("params") or {}, message.get("id")
    if ident is None:
        return None   # a notification
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = dict(protocolVersion=asked if asked in ("2024-11-05", "2025-03-26", "2025-06-18") else "2025-06-18",
                      capabilities=dict(tools=dict(listChanged=False)), serverInfo=dict(name="idlebeat", version=VERSION),
                      instructions="Idlebeat delivers files and short notes to the user's phone and Mac. When the "
                                   "user asks for a file, send it with send_file.")
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = dict(tools=MCP_TOOLS)
    elif method == "tools/call":
        args = params.get("arguments") or {}
        try:
            if params.get("name") == "send_file":
                real = sendable(args.get("path"))
                ident, name, size = store(real, str(args.get("note") or ""), sender)
                events.emit("file", id=ident, name=name, size=size, text=str(args.get("note") or "")[:600], sender=sender)
                text = "Sent %s (%s) to the user's Idlebeat app." % (name, human(size))
            elif params.get("name") == "send_note":
                body = str(args.get("text") or "").strip()
                if not body:
                    raise ValueError("Write the message in text.")
                ident = secrets.token_hex(8)
                with database() as db:
                    db.execute("INSERT INTO inbox VALUES (?,?,?,?,?,?,?,?,?,0)",
                               (ident, "note", "", 0, "", body[:2000], "", sender, time.time()))
                events.emit("note", id=ident, text=body[:600], sender=sender)
                text = "The note is in the user's Idlebeat inbox."
            else:
                return dict(jsonrpc="2.0", id=ident, error=dict(code=-32602, message="Unknown tool"))
            result = dict(content=[dict(type="text", text=text)])
        except (ValueError, OSError, zipfile.BadZipFile) as e:
            result = dict(content=[dict(type="text", text=str(e))], isError=True)
    else:
        return dict(jsonrpc="2.0", id=ident, error=dict(code=-32601, message="Method not found"))
    return dict(jsonrpc="2.0", id=ident, result=result)


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return ("%d %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= 1000


# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    def reply(self, code, data, mime="application/json", headers=None):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith(("text/", "application/json")) else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def account(self):
        scheme, _, key = self.headers.get("Authorization", "").partition(" ")
        if scheme == "Bearer" and key:
            with database() as db:
                return db.execute("SELECT name,role FROM accounts WHERE digest=?", (digest(key),)).fetchone()

    def query(self):
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ASSETS:
            name, mime = ASSETS[path]
            return self.reply(200, (WEB / name).read_bytes(), mime)
        if path.startswith("/dl/"):
            return self.download(path)
        if path == "/mcp":
            return self.reply(405, "Use POST for MCP (streamable HTTP, JSON responses)", headers={"Allow": "POST"})
        if not path.startswith("/api/"):
            return self.reply(404, "Unknown endpoint")
        account = self.account()
        if not account or account[1] == "agent":
            return self.reply(401, "Enter a valid account key")
        q = self.query()
        try:
            if path == "/api/sessions":
                return self.reply(200, dashboard(account))
            if path == "/api/events":
                try:
                    seq = int(q.get("since", "0"))
                except ValueError:
                    seq = 0
                return self.reply(200, events.since(seq, q.get("boot", ""), account[1] == "operator"))
            if account[1] != "operator":
                return self.reply(403, "Operator access required")
            if path == "/api/inbox":
                return self.reply(200, dict(items=inbox()))
            row = find(q.get("pid"))
            if not row:
                return self.reply(404, "That session has ended")
            if path == "/api/conversation":
                fork_of = None
                if row["tmux"]:
                    with database() as db:
                        found = db.execute("SELECT session FROM forks WHERE name=?", (row["tmux"],)).fetchone()
                    fork_of = found[0] if found else None
                try:
                    return self.reply(200, conversation.read(row, q.get("subagent"), fork_of))
                except KeyError:
                    return self.reply(404, "Unknown subagent")
            if path == "/api/screen":
                if not row["tmux"]:
                    return self.reply(409, "Only sessions in tmux have a screen Idlebeat can show")
                text = tmux("capture-pane", "-p", "-J", "-S", "-80", "-t", "=" + row["tmux"] + ":")
                return self.reply(200, dict(text=text[-40000:]))
            if path == "/api/export":
                stamp = time.strftime("%Y%m%d-%H%M")
                return self.reply(200, dict(url=link("export", str(row["pid"]), "%s-%s-%s.md" % (row["provider"], Path(row["cwd"]).name or "session", stamp))))
            return self.reply(404, "Unknown endpoint")
        except (OSError, subprocess.SubprocessError, sqlite3.Error):
            return self.reply(503, "Inventory unavailable. Check procfs and tmux on the server.")

    do_HEAD = do_GET

    def download(self, path):
        parts = path.split("/")   # ['', 'dl', kind, ident, expires, sig, name]
        if len(parts) != 7 or parts[2] not in ("file", "export") or not parts[4].isdigit():
            return self.reply(404, "Unknown link")
        kind, ident, expires, sig = parts[2], parts[3], int(parts[4]), parts[5]
        if expires < time.time() or not hmac.compare_digest(sig, sign(kind, ident, expires)):
            return self.reply(403, "This link has expired. Open it again from Idlebeat.")
        inline = self.query().get("inline") == "1"
        if kind == "export":
            row = find(ident)
            if not row:
                return self.reply(404, "That session has ended")
            body = conversation.markdown(row, conversation.read(row)).encode()
            name, mime = urllib.parse.unquote(parts[6]), "text/markdown"
        else:
            if not re.fullmatch(r"[0-9a-f]{16}", ident):
                return self.reply(404, "Unknown file")
            with database() as db:
                item = db.execute("SELECT name,mime FROM inbox WHERE id=? AND kind='file'", (ident,)).fetchone()
            if not item:
                return self.reply(404, "That file was deleted")
            name, mime = item
            try:
                body = (STATE / "inbox" / ident / name).read_bytes()
            except OSError:
                return self.reply(404, "That file is gone")
        disposition = "inline" if inline and mime in INLINE else "attachment"
        quoted = urllib.parse.quote(name)
        # Files from agents are served from the dashboard's own origin: never let one run as a page.
        self.reply(200, body, mime if disposition == "inline" else "application/octet-stream", headers={
            "Content-Disposition": "%s; filename*=UTF-8''%s" % (disposition, quoted),
            "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        account = self.account()
        if not account:
            return self.reply(401, "Sign in first")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 256 << 10:
                return self.reply(400, "Invalid request size")
            data = json.loads(self.rfile.read(size))
        except (ValueError, TypeError):
            return self.reply(400, "Invalid request")
        if path == "/mcp":
            if account[1] not in ("agent", "operator"):
                return self.reply(403, "Use an agent key for MCP")
            messages = data if isinstance(data, list) else [data]
            if not all(isinstance(m, dict) for m in messages):
                return self.reply(400, "Invalid JSON-RPC message")
            answers = [a for a in (mcp_call(m, account[0]) for m in messages) if a]
            if not answers:
                return self.reply(202, b"", "application/json")
            return self.reply(200, answers if isinstance(data, list) else answers[0])
        if account[1] != "operator":
            return self.reply(403, "Operator access required")
        if not isinstance(data, dict):
            return self.reply(400, "Expected an object")
        try:
            return self.reply(*self.act(path, data))
        except (ValueError, TypeError):
            self.reply(400, "Invalid request")
        except (OSError, subprocess.SubprocessError, sqlite3.Error):
            self.reply(409, "Session operation failed. Refresh and check the server.")

    def act(self, path, data):
        with database() as db:
            if path == "/api/start":
                tool, prompt = data.get("provider"), data.get("prompt") or ""
                if tool not in TOOLS or not shutil.which(tool):
                    return 400, "CLI unavailable on server PATH"
                if not isinstance(prompt, str) or len(prompt) > 100000:
                    return 400, "Prompt too long"
                folder = launch_folder(data.get("cwd"))
                if not folder:
                    return 400, "Folder must be an existing folder in the server account's home"
                name = start(db, tool, folder, prompt.strip())
                return 200, {"ok": True, "name": name, "cwd": str(folder)}
            if path == "/api/stop":
                name = data.get("name")
                if not isinstance(name, str) or not db.execute("SELECT 1 FROM managed WHERE name=?", (name,)).fetchone():
                    return 404, "Unknown managed session"
                tmux("kill-session", "-t", "=" + name)
                db.execute("DELETE FROM managed WHERE name=?", (name,))
                return 200, {"ok": True}
            if path == "/api/inbox/seen":
                db.execute("UPDATE inbox SET seen=1")
                return 200, {"ok": True}
            if path == "/api/inbox/delete":
                ident = data.get("id")
                if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{16}", ident):
                    return 400, "Unknown item"
                db.execute("DELETE FROM inbox WHERE id=?", (ident,))
                shutil.rmtree(STATE / "inbox" / ident, ignore_errors=True)
                return 200, {"ok": True}
        row = find(data.get("pid"))
        if not row:
            return 404, "That session has ended"
        if path in ("/api/send", "/api/keys"):
            if not row["tmux"]:
                return 409, "Idlebeat can only type into sessions that run in tmux"
            target = "=" + row["tmux"] + ":"
            if path == "/api/keys":
                key = KEYS.get(data.get("key"))
                if not key:
                    return 400, "Unknown key"
                tmux("send-keys", "-t", target, key)
                return 200, {"ok": True}
            text = data.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 100000:
                return 400, "Write a message first"
            buffer = "idlebeat-" + secrets.token_hex(4)
            tmux("set-buffer", "-b", buffer, "--", text.rstrip("\n"))
            tmux("paste-buffer", "-d", "-p", "-b", buffer, "-t", target)
            time.sleep(0.25)   # let the agent's input box take the paste before Enter submits it
            tmux("send-keys", "-t", target, "Enter")
            return 200, {"ok": True}
        if path == "/api/handoff":
            tool, mode = data.get("provider"), data.get("mode", "handoff")
            note = data.get("note") or ""
            if tool not in TOOLS or not shutil.which(tool):
                return 400, "That CLI isn't installed on this server"
            if not isinstance(note, str) or len(note) > 20000:
                return 400, "Note too long"
            folder = launch_folder(row["cwd"])
            if not folder:
                return 400, "This session's folder can't be used for a new session"
            convo = conversation.read(row)
            with database() as db:
                if mode == "fork":
                    if tool != row["provider"] or tool not in ("claude", "codex") or not convo.get("session"):
                        return 400, "Only Claude Code and Codex sessions can be forked with their full context"
                    name = start(db, tool, folder, note.strip(), resume=convo["session"])
                    db.execute("INSERT OR REPLACE INTO forks VALUES (?,?)", (name, convo["session"]))
                    return 200, {"ok": True, "name": name, "cwd": str(folder)}
                file = conversation.handoff_file(dict(row, cwd=str(folder)), convo)
                prompt = conversation.handoff_prompt(convo["name"], ".idlebeat/" + file.name, convo.get("limit"), note)
                name = start(db, tool, folder, prompt)
            return 200, {"ok": True, "name": name, "cwd": str(folder), "file": str(file)}
        return 404, "Unknown endpoint"


# ------------------------------------------------------------------ command line

def mcp_setup(name):
    """Make an agent key and register Idlebeat's MCP server with every CLI installed here."""
    addr = output("tailscale", "ip", "-4")
    url = "http://%s:8840/mcp" % addr
    key = secrets.token_urlsafe(32)
    with database() as db:
        db.execute("INSERT OR REPLACE INTO accounts VALUES (?,?,?)", (name, "agent", digest(key)))
    header = "Authorization: Bearer " + key
    done = []
    steps = {
        "claude": [["mcp", "remove", "-s", "user", "idlebeat"], ["mcp", "add", "-s", "user", "--transport", "http", "idlebeat", url, "--header", header]],
        "gemini": [["mcp", "remove", "-s", "user", "idlebeat"], ["mcp", "add", "-s", "user", "-t", "http", "idlebeat", url, "-H", header]],
        "agy": [["mcp", "remove", "idlebeat"], ["mcp", "add", "-t", "http", "-H", header, "idlebeat", url]],
    }
    for tool, commands in steps.items():
        exe = shutil.which(tool)
        if not exe:
            continue
        # From ~/Desktop: agent-jail refuses to start an agent in the home folder itself.
        where = Path.home() / "Desktop" if (Path.home() / "Desktop").is_dir() else Path.home()
        for args in commands:
            r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=60, cwd=where)
        reason = (r.stderr or r.stdout).strip().splitlines()[-1:] if r.returncode else []
        done.append(tool + (" ok" if not r.returncode else " FAILED (%s)" % (reason[0] if reason else r.returncode)))
    if shutil.which("codex"):
        config = Path.home() / ".codex/config.toml"
        text = config.read_text() if config.exists() else ""
        if text:
            shutil.copyfile(config, config.with_name("config.toml.bak-idlebeat"))
        text = re.sub(r"(?ms)^\[mcp_servers\.idlebeat\]\n.*?(?=^\[|\Z)", "", text).rstrip() + "\n\n"
        text += '[mcp_servers.idlebeat]\nurl = "%s"\nhttp_headers = { Authorization = "Bearer %s" }\n' % (url, key)
        config.parent.mkdir(exist_ok=True)
        fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        done.append("codex ok")
    print("MCP server %s registered as 'idlebeat' with: %s" % (url, ", ".join(done) or "no CLI found"))
    print("Agents can now send files with the send_file tool. Sessions started before now need a restart.")


def pairing_link(key, port=8840):
    """Opened on the phone (from a QR code, say), it adds this server and its key to the Android app."""
    try:
        addr = output("tailscale", "ip", "-4")
    except (OSError, subprocess.SubprocessError):
        addr = "<server tailscale ip>"
    query = urllib.parse.urlencode(dict(server="http://%s:%d/" % (addr, port), name=socket.gethostname().split(".")[0], key=key))
    return "idlebeat://add?" + query


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    sub = cli.add_subparsers(dest="command", required=True)
    issue = sub.add_parser("account", help="Create or rotate an account key")
    issue.add_argument("name")
    issue.add_argument("--if-new", action="store_true", help="Keep existing credentials")
    issue.add_argument("--role", choices=ROLES, default="viewer")
    issue.add_argument("--link", action="store_true", help="Also print an idlebeat:// link that adds this server to the phone app")
    sub.add_parser("revoke").add_argument("name")
    setup = sub.add_parser("mcp-setup", help="Register Idlebeat's MCP server (send files to the app) with the CLIs here")
    setup.add_argument("--name", default="agents")
    demo = sub.add_parser("demo", help="Run the dashboard with made-up sessions on 127.0.0.1")
    demo.add_argument("--port", type=int, default=8841)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8840)
    args = cli.parse_args()
    if args.command == "demo":
        import demo as demo_server
        return demo_server.serve(args.port)
    if args.command == "mcp-setup":
        return mcp_setup(args.name)
    with database() as db:
        if args.command == "account":
            key = secrets.token_urlsafe(32)
            statement = "INSERT OR IGNORE" if args.if_new else "INSERT OR REPLACE"
            changed = db.execute(statement + " INTO accounts VALUES (?,?,?)", (args.name, args.role, digest(key)))
            if changed.rowcount:
                print(key)
                if args.link:
                    print(pairing_link(key))
            else:
                print("Account already configured. Use your existing key.")
        elif args.command == "revoke":
            db.execute("DELETE FROM accounts WHERE name=?", (args.name,))
    if args.command == "serve":
        if not sys.platform.startswith("linux"):
            cli.error("The service requires Linux")
        addr = output("tailscale", "ip", "-4")
        if ipaddress.ip_address(addr) not in ipaddress.ip_network("100.64.0.0/10"):
            cli.error("Tailscale IPv4 address unavailable")
        threading.Thread(target=watch, daemon=True).start()
        ThreadingHTTPServer((addr, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
