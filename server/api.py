"""The HTTP server: the dashboard's files, the JSON API the apps use, download links and the MCP endpoint.

Every API call needs an account key. Viewers may only see which sessions run; operators can read, start, type
into and stop them; agent keys only reach the MCP endpoint.
"""
import hmac
import json
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import agents
import compact
import conversation
import crew
import events
import history
import inbox
import launch
import limits
import places
import sessions
import share
import state
from launch import Refused

VERSION = "0.8.0"
WEB = Path(__file__).resolve().parents[1] / "web"
KINDS = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
ASSETS = {"/" + p.name: (p.name, KINDS[p.suffix]) for p in WEB.iterdir() if p.suffix in KINDS}
ASSETS["/"] = ASSETS["/index.html"]
ROLES = ("viewer", "operator", "agent")   # agent: only the MCP endpoint (send files and notes to the app)
MAX_BODY = 256 << 10
INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp", "text/plain", "application/pdf"}
KEY = re.compile(r"[a-z][a-z0-9-]{0,23}:[A-Za-z0-9][A-Za-z0-9_-]{5,79}")


# ---------------------------------------------------------------- what the apps ask for

def export_name(provider, cwd):
    return "%s-%s-%s.md" % (provider, Path(cwd).name or "session", time.strftime("%Y%m%d-%H%M"))


def dashboard(account):
    found = sessions.rows()
    operator = account[1] == "operator"
    about = {a["id"]: a for a in agents.describe()}
    for row in found:
        word = sessions.status(row)
        if word:
            row["status"] = word
        look = conversation.glance(row)
        if not operator:   # viewers see which model runs, not what was said
            look.update(prompt="", title="", key="", session="")
        row.update(look)
        for private in ("resumed", "first", "asked", "above", "parents", "named", "told", "pane"):
            row.pop(private, None)
        a = about.get(row["provider"], {})
        row["can_switch"] = bool(row["managed"] and a.get("switch"))
        row["can_compact"] = bool(row["tmux"] and a.get("compact"))
    unseen = inbox.items(True) if operator else []
    return dict(host=socket.gethostname(), account=account[0], role=account[1], os="darwin" if sys.platform == "darwin" else "linux", home=str(Path.home()),
                tools=agents.installed(), agents=[{k: v for k, v in a.items() if k != "spec"} for a in about.values()],
                sessions=found, version=VERSION, jobs=[j for j in compact.jobs() if j["status"] == "running"] if operator else [],
                inbox=dict(unseen=len(unseen), newest=unseen[0] if unseen else None))


def may_add_agents():
    """Agents added from the app are commands that will run here: fine inside agent-jail, else the server's owner
    has to allow it once on the server itself."""
    return sessions.LOCAL or bool(places.jail()) or state.setting("custom_agents") == "on"


def number(value, default, most):
    try:
        return max(0, min(most, int(value)))
    except (TypeError, ValueError):
        return default


def get_agents(q):
    out = agents.catalog(wait=q.get("wait") == "1")
    return dict(out, can_add=may_add_agents(), jailed=bool(places.jail()), folders=history.folders())


def get_history(q):
    return history.search(q.get("agent", ""), q.get("q", "")[:200], q.get("one_shot") == "1", number(q.get("offset"), 0, 10 ** 6),
                          number(q.get("limit"), history.PAGE, 200) or history.PAGE, launch.live(sessions.rows()))


def get_conversation(q):
    if q.get("key"):
        ref = history.find(q["key"])
        if not ref:
            raise Refused(404, "That session is gone")
        try:
            out = conversation.read(ref, q.get("subagent"))
        except KeyError:
            raise Refused(404, "Unknown subagent")
        return dict(out, pid=launch.live(sessions.rows()).get(ref.key, 0))
    row = _row(q)
    try:
        return conversation.of(row, q.get("subagent"), sessions.fork_of(row))
    except KeyError:
        raise Refused(404, "Unknown subagent")


def _row(q):
    row = sessions.find(q.get("pid"))
    if not row:
        raise Refused(404, "That session has ended")
    return row


def _in_tmux(q, why):
    row = _row(q)
    if not row["tmux"]:
        raise Refused(409, why)
    return row


def get_screen(q):
    row = _in_tmux(q, "Only sessions in tmux have a screen Idlebeat can show")
    return dict(text=sessions.screen(row["tmux"])[-40000:])


def get_export(q):
    if q.get("key"):
        ref = history.find(q["key"])
        if not ref or not KEY.fullmatch(q["key"]):
            raise Refused(404, "That session is gone")
        return dict(url=state.link("past", ref.key, export_name(ref.agent, ref.cwd)))
    row = _row(q)
    return dict(url=state.link("export", str(row["pid"]), export_name(row["provider"], row["cwd"])))


def started(plan):
    name = sessions.start(plan)
    history.forget()
    out = dict(ok=True, name=name, cwd=str(plan.folder))
    if plan.file:
        out["file"] = plan.file
    if plan.copy:
        out["copy"] = plan.copy
    return out


def post_start(data):
    return started(launch.fresh(data))


def post_handoff(data):
    return started(launch.onward(data, sessions.rows()))


def post_stop(data):
    sessions.stop(data.get("name"))
    return dict(ok=True)


def post_switch(data):
    """What isn't mentioned stays as it is; "" goes back to the agent's own default."""
    model, effort = launch.options(data)
    row = _row(data)
    if "model" not in data or "effort" not in data:
        now = conversation.context(agents.get(row["provider"]), conversation.ref_of(row), row.get("asked"))
        model, effort = data.get("model", now["model"]), data.get("effort", now["effort"])
    return dict(ok=True, name=sessions.restart(row, model, effort, data.get("force") is True))


def post_compact(data):
    if data.get("here"):
        sessions.compact_here(_row(data), launch.words(data, "note", 2000))
        return dict(ok=True)
    return dict(ok=True, job=compact.begin(data, sessions.rows(), sessions.start, sessions.stop))


def post_send(data):
    row = _in_tmux(data, "Idlebeat can only type into sessions that run in tmux")
    text = data.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > launch.MAX_PROMPT:
        raise Refused(400, "Write a message first")
    sessions.type_text(row["tmux"], text)
    return dict(ok=True)


def post_keys(data):
    sessions.press(_in_tmux(data, "Idlebeat can only type into sessions that run in tmux")["tmux"], data.get("key"))
    return dict(ok=True)


def post_seen(data):
    with state.database() as db:
        db.execute("UPDATE inbox SET seen=1")
    return dict(ok=True)


def post_delete(data):
    ident = data.get("id")
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{16}", ident):
        raise Refused(400, "Unknown item")
    with state.database() as db:
        db.execute("DELETE FROM inbox WHERE id=?", (ident,))
    shutil.rmtree(state.STATE / "inbox" / ident, ignore_errors=True)
    return dict(ok=True)


def post_agent_save(data):
    if not may_add_agents():
        raise Refused(403, "Agents added here run commands on the server. Allow it once there: "
                           "python3 ~/.local/share/idlebeat/server/manager.py custom-agents on")
    try:
        agent = agents.save(data.get("agent"), data.get("editing") if isinstance(data.get("editing"), str) else "")
    except ValueError as e:
        raise Refused(400, str(e))
    return dict(ok=True, agent=agent.describe())


def post_agent_delete(data):
    agent = agents.get(data.get("id"))
    if agent and agent.custom and any(r["provider"] == agent.id for r in sessions.rows()):
        raise Refused(409, "%s is running. Stop its sessions first: without it here, Idlebeat couldn't show them" % agent.name)
    if not agents.remove(data.get("id")):
        raise Refused(404, "Only agents added in the app can be removed")
    return dict(ok=True)


def post_agents_refresh(data):
    agents.forget_models()
    return get_agents(dict(wait="1"))


# ---------------------------------------------------------------- the hierarchy

def look_around(most=4):
    """A Mac has no service watching: scan when somebody looks. The server's own watcher does it every few seconds."""
    if time.time() - crew.scanned() > (most if sessions.LOCAL else 30):
        crew.scan(sessions.rows(), sessions.status)


def get_crew(q):
    look_around()
    return dict(crew.tree(), sharing=share.about())


def _text(data, key):
    return data[key] if isinstance(data.get(key), str) else ""


def post_crew_add(data):
    boss = data.get("boss") if isinstance(data.get("boss"), str) else None
    return crew.add(_text(data, "ref"), boss, _text(data, "name"), _text(data, "role"), _text(data, "task"), data.get("job") is True)


def post_crew_share(data):
    if not sessions.LOCAL or not isinstance(data.get("servers"), list):
        raise Refused(400, "Only the Mac app shows its computer on a server")
    return share.to(data["servers"], lambda: look_around(share.EVERY - 2))


POST_CREW = {"/api/crew/report": crew.received, "/api/crew/add": post_crew_add, "/api/crew/share": post_crew_share,
             "/api/crew/move": lambda d: crew.move(_text(d, "ref"), _text(d, "boss")),
             "/api/crew/note": lambda d: crew.say(_text(d, "ref"), _text(d, "note")),
             "/api/crew/done": lambda d: crew.done(_text(d, "ref"), d.get("ok") is not False, _text(d, "note")),
             "/api/crew/forget": lambda d: crew.forget([_text(d, "ref")], d.get("finished") is True),
             "/api/crew/juice": lambda d: limits.connect(d.get("url"), d.get("key")),
             "/api/crew/account": lambda d: limits.rename(d.get("id"), d.get("label"))}


GET = {"/api/agents": get_agents, "/api/history": get_history, "/api/conversation": get_conversation, "/api/screen": get_screen,
       "/api/export": get_export, "/api/inbox": lambda q: dict(items=inbox.items()), "/api/jobs": lambda q: dict(jobs=compact.jobs()),
       "/api/crew": get_crew}
POST = {"/api/start": post_start, "/api/handoff": post_handoff, "/api/stop": post_stop, "/api/switch": post_switch,
        "/api/compact": post_compact, "/api/send": post_send, "/api/keys": post_keys, "/api/inbox/seen": post_seen,
        "/api/inbox/delete": post_delete, "/api/agents/save": post_agent_save, "/api/agents/delete": post_agent_delete,
        "/api/agents/refresh": post_agents_refresh, **POST_CREW}


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        """Say nothing about requests that worked: the apps ask every few seconds."""
        if not str(getattr(code, "value", code)).startswith(("1", "2", "3")):
            super().log_request(code, size)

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
            with state.database() as db:
                return db.execute("SELECT name,role FROM accounts WHERE digest=?", (state.digest(key),)).fetchone()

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
                return self.reply(200, events.since(number(q.get("since"), 0, 1 << 60), q.get("boot", ""), account[1] == "operator"))
            if account[1] != "operator":
                return self.reply(403, "Operator access required")
            if path not in GET:
                return self.reply(404, "Unknown endpoint")
            return self.reply(200, GET[path](q))
        except Refused as e:
            self.reply(e.code, e.why)
        except (OSError, subprocess.SubprocessError, sqlite3.Error) as e:
            print("%s: %s" % (path, e), file=sys.stderr)
            self.reply(503, "Inventory unavailable. Check procfs and tmux on the server.")

    do_HEAD = do_GET

    def download(self, path):
        parts = path.split("/")   # ['', 'dl', kind, ident, expires, sig, name]
        if len(parts) != 7 or parts[2] not in ("file", "export", "past") or not parts[4].isdigit():
            return self.reply(404, "Unknown link")
        kind, ident, expires, sig = parts[2], urllib.parse.unquote(parts[3]), int(parts[4]), parts[5]
        if expires < time.time() or not hmac.compare_digest(sig, state.sign(kind, ident, expires)):
            return self.reply(403, "This link has expired. Open it again from Idlebeat.")
        inline = self.query().get("inline") == "1"
        if kind == "file":
            if not re.fullmatch(r"[0-9a-f]{16}", ident):
                return self.reply(404, "Unknown file")
            with state.database() as db:
                item = db.execute("SELECT name,mime FROM inbox WHERE id=? AND kind='file'", (ident,)).fetchone()
            if not item:
                return self.reply(404, "That file was deleted")
            name, mime = item
            try:
                body = (state.STATE / "inbox" / ident / name).read_bytes()
            except OSError:
                return self.reply(404, "That file is gone")
        else:
            row = sessions.find(ident) if kind == "export" else None
            ref = history.find(ident) if kind == "past" else None
            if not row and not ref:
                return self.reply(404, "That session has ended")
            convo = conversation.of(row, limit=None) if row else conversation.read(ref, limit=None)
            body = conversation.markdown(dict(convo, cwd=row["cwd"] if row else ref.cwd)).encode()
            name, mime = urllib.parse.unquote(parts[6]), "text/markdown"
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
            if not 0 < size <= MAX_BODY:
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
            answers = [a for a in (inbox.mcp(m, account[0], VERSION) for m in messages) if a]
            if not answers:
                return self.reply(202, b"", "application/json")
            return self.reply(200, answers if isinstance(data, list) else answers[0])
        if account[1] != "operator":
            return self.reply(403, "Operator access required")
        if not isinstance(data, dict):
            return self.reply(400, "Expected an object")
        if path not in POST:
            return self.reply(404, "Unknown endpoint")
        try:
            self.reply(200, POST[path](data))
        except Refused as e:
            self.reply(e.code, e.why)
        except (ValueError, TypeError) as e:
            print("%s: %s" % (path, e), file=sys.stderr)
            self.reply(400, "Invalid request")
        except (OSError, subprocess.SubprocessError, sqlite3.Error) as e:
            print("%s: %s" % (path, e), file=sys.stderr)
            self.reply(409, "Session operation failed. Refresh and check the server.")
