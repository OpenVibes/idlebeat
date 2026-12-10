"""Demo server: the real dashboard with made-up sessions, for trying the UI and for screenshots.

    python3 server/manager.py demo [--port 8841]

Binds 127.0.0.1 only. Sign in with the key `demo`. Nothing here touches the real machine:
sessions are invented and "New session" / "Stop" only change this in-memory list.
"""
import json
import os
import random
import secrets
import struct
import threading
import time
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import events

WEB = Path(__file__).resolve().parents[1] / "web"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/icon.svg": ("icon.svg", "image/svg+xml")}
HOME = "/home/demo"
KEY = "demo"

_lock = threading.Lock()
_started = time.time()
# pid, agent, folder, where, mode, tmux, managed, sandboxed, age (s) at start, memory MB, busy share
_sessions = [
    [41207, "claude", "projects/orbit-api", "tmux", "interactive", "claude-7c21e0", True, True, 3 * 3600 + 720, 412, .7],
    [41388, "codex", "projects/orbit-api", "tmux", "interactive", "codex-19be44", True, True, 2 * 3600 + 300, 236, .5],
    [52011, "claude", "projects/orbit-api", "VS Code", "ide", "", False, False, 47 * 60, 318, .25],
    [52990, "gemini", "projects/pixel-garden", "Terminal", "interactive", "", False, False, 25 * 60, 198, .4],
    [53120, "agy", "projects/pixel-garden", "tmux", "interactive", "agy-5d0a91", True, True, 18 * 60, 264, .15],
    [54002, "claude", "notes", "SSH", "headless", "", False, False, 95, 171, .9],
    [54410, "codex", "dotfiles", "Terminal", "interactive", "", False, False, 9 * 3600 + 1200, 144, 0],
]


T0 = time.time()


def ago(minutes):
    return T0 - minutes * 60


def tool(text, at, **extra):
    return dict(role="tool", text=text, at=at, **extra)


# Made-up conversations, keyed by pid. Times are minutes before the demo started.
_talk = {
    41207: dict(title="rate-limit-orbits", session="7c21e0d4-demo", subagents=[
        dict(id="a91f02c", description="Write integration tests for the limiter", type="general-purpose", model="claude-sonnet-5-5",
             status="running", background=True, prompt="Add integration tests for the token-bucket limiter in api/limits.py…", at=ago(6), last=T0 - 20, size=48000),
        dict(id="b17e9d0", description="Audit the auth middleware", type="Explore", model="claude-haiku-5-5",
             status="done", background=False, prompt="Find every place that reads the API key header…", at=ago(14), last=ago(11), size=21000)],
        messages=[
        dict(role="user", text="The /v1/orbits endpoint gets hammered by one client. Add per-key rate limiting: 60 requests a minute, with a Retry-After header.", at=ago(19)),
        dict(role="agent", text="I'll look at how requests are authenticated first, so the limit can key on the API key rather than the IP.", at=ago(19)),
        tool("Read: api/server.py", ago(18)), tool("Grep: X-Api-Key", ago(18)),
        tool("Subagent: Audit the auth middleware", ago(14), subagent="b17e9d0"),
        dict(role="agent", text="The key is resolved in `auth.resolve_key()` before routing, so the limiter can sit right after it.\n\nPlan:\n- a token bucket per key in `api/limits.py` (60/min, burst 10)\n- `429` with `Retry-After` when empty\n- tests for the edge cases", at=ago(10)),
        tool("Write: api/limits.py", ago(9)), tool("Edit: api/server.py", ago(8)), tool("Bash: pytest -q tests/test_limits.py", ago(7)),
        dict(role="user", text="Also exempt the health check.", at=ago(6), queued=True),
        dict(role="agent", text="Done: `/healthz` skips the limiter. **12 tests pass.** I've started a subagent to write integration tests against a running server while I update the docs.", at=ago(6)),
        tool("Subagent: Write integration tests for the limiter", ago(6), subagent="a91f02c"),
        tool("Edit: docs/api.md", ago(3)),
    ]),
    41388: dict(title="", session="019be44-demo", subagents=[], limit="You've hit your usage limit. Try again at 4:10 PM.", messages=[
        dict(role="user", text="Migrate the orbit store from SQLite to Postgres, keep the old file as a fallback for one release.", at=ago(70)),
        dict(role="agent", text="Starting with the schema: three tables, and the `orbit_events` index needs a partial index in Postgres.", at=ago(69)),
        tool("shell: rg -n sqlite3 api/", ago(68)), tool("apply_patch: api/store/postgres.py", ago(60)), tool("shell: pytest -q", ago(52)),
        dict(role="agent", text="Schema and the read path are done. Moving the write path now.", at=ago(41)),
        tool("apply_patch: api/store/__init__.py", ago(40)),
        dict(role="note", text="You've hit your usage limit. Try again at 4:10 PM.", at=ago(38), kind="limit"),
    ]),
    53120: dict(title="", session="", subagents=[], partial=True, messages=[
        dict(role="user", text="Make the garden tiles animate when a plant levels up.", at=ago(17)),
        dict(role="user", text="Smaller: 4px bounce, 180 ms.", at=ago(9)),
    ]),
    52011: dict(title="", session="52011-demo", subagents=[], messages=[
        dict(role="user", text="Why does the orbit list flash on refresh?", at=ago(40)),
        dict(role="agent", text="The list is rebuilt from scratch on every poll. Keying rows by id and patching only changed cells fixes it.", at=ago(39)),
        tool("Edit: web/orbits.js", ago(38))]),
    52990: dict(title="", session="g-demo", subagents=[], messages=[
        dict(role="user", text="Draw the plant sprites at 2x for retina.", at=ago(22)),
        dict(role="agent", text="Exported the 14 sprites at 64 px into `assets/2x/` and switched the loader to `srcset`.", at=ago(20))]),
    54002: dict(title="", session="n-demo", subagents=[], messages=[
        dict(role="user", text="Summarise this week's notes into notes/weekly.md", at=ago(1.5))]),
    54410: dict(title="", session="d-demo", subagents=[], messages=[
        dict(role="user", text="Clean up my zsh aliases and remove the ones I never use.", at=ago(560)),
        dict(role="agent", text="Removed 23 unused aliases, kept a backup at `~/.zsh_aliases.bak`.", at=ago(555))]),
}

_inbox = [
    dict(id="1a2b3c4d5e6f7a8b", kind="file", name="orbit-latency.png", mime="image/png", size=48213, note="p95 latency before and after the limiter",
         source=HOME + "/projects/orbit-api/bench/orbit-latency.png", sender="agents", created=T0 - 4 * 60, seen=False),
    dict(id="2b3c4d5e6f7a8b9c", kind="note", name="", mime="", size=0, note="The integration tests are running; I'll send the report when they finish.",
         source="", sender="agents", created=T0 - 9 * 60, seen=False),
    dict(id="3c4d5e6f7a8b9c0d", kind="file", name="limits-report.md", mime="text/markdown", size=3412, note="What changed and how to tune the limits",
         source=HOME + "/projects/orbit-api/limits-report.md", sender="agents", created=T0 - 26 * 60, seen=True),
]


def png(w=640, h=360):
    """A small chart-like picture, made here so the demo needs no image files."""
    rows = []
    for y in range(h):
        line = bytearray([0])
        for x in range(w):
            before = h - 40 - int(200 * (0.5 + 0.5 * __import__("math").sin(x / 45)) * 0.9)
            after = h - 40 - int(70 + 20 * __import__("math").sin(x / 30))
            r, g, b = 11, 12, 15
            if abs(y - before) < 2:
                r, g, b = 255, 107, 94
            elif abs(y - after) < 2:
                r, g, b = 198, 243, 107
            elif y % 60 == 0:
                r, g, b = 35, 39, 47
            line += bytes((r, g, b))
        rows.append(bytes(line))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


SCREEN = """ ✻ Updating docs/api.md

   ⎿  Added a "Rate limits" section (60/min per key, burst 10, Retry-After)

 ● Subagent: Write integration tests for the limiter (running in the background)

╭──────────────────────────────────────────────────────────────────────╮
│ >                                                                    │
╰──────────────────────────────────────────────────────────────────────╯
  ⏵⏵ accept edits on (shift+tab to cycle)            ~/projects/orbit-api
"""


def last_prompt(pid):
    users = [m for m in _talk.get(pid, {}).get("messages", []) if m["role"] == "user"]
    return users[-1]["text"] if users else ""


def snapshot(role):
    now = time.time()
    rows = []
    with _lock:
        for pid, tool_, folder, where, mode, tmux, managed, jail, age, mem, share in _sessions:
            # A session is busy in stretches: flip a slow coin per 20-second window.
            window = int((now - _started) / 20)
            busy = random.Random(pid * 7919 + window).random() < share
            cpu = random.uniform(9, 46) if busy else random.uniform(0, 1.5)
            subs = sum(1 for s in _talk.get(pid, {}).get("subagents", []) if s["status"] == "running")
            row = dict(pid=pid, parent=1, provider=tool_, cwd=f"{HOME}/{folder}", age=int(age + now - _started),
                       terminal=f"/dev/pts/{pid % 9}" if where in ("tmux", "Terminal", "SSH") else "",
                       sandboxed=jail, where=where, mode=mode, cpu=round(cpu, 1), rss=mem << 20,
                       active=cpu >= 5, tmux=tmux, managed=managed, prompt=last_prompt(pid), subagents=subs)
            if tool_ == "claude":
                row["status"] = "waiting" if pid == 52011 else "busy" if busy else "idle"
            rows.append(row)
        unseen = [i for i in _inbox if not i["seen"]]
    rows.sort(key=lambda r: r["age"])
    return dict(host="demo-server", account="demo", role=role, os="linux", home=HOME, version="0.5.0",
                tools=["claude", "codex", "gemini", "agy"], sessions=rows,
                inbox=dict(unseen=len(unseen), newest=dict(unseen[0], url=link(unseen[0])) if unseen else None))


def link(item):
    return "/dl/file/%s/%d/demo/%s" % (item["id"], int(time.time()) + 900, urllib.parse.quote(item["name"]))


def conversation(pid, subagent=""):
    t = _talk.get(pid) or dict(messages=[], subagents=[])
    tool_ = next((s[1] for s in _sessions if s[0] == pid), "claude")
    names = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI", "agy": "Antigravity (agy)"}
    msgs = t["messages"]
    if subagent:
        sub = next((s for s in t["subagents"] if s["id"] == subagent), None)
        if not sub:
            return None
        msgs = [dict(role="user", text=sub["prompt"], at=sub["at"]),
                dict(role="agent", text="Starting with the happy path, then the edge cases.", at=sub["at"] + 30),
                tool("Read: api/limits.py", sub["at"] + 40), tool("Write: tests/integration/test_limits_live.py", sub["at"] + 90),
                tool("Bash: pytest -q tests/integration", sub["at"] + 150)]
        if sub["status"] == "done":
            msgs.append(dict(role="agent", text="Two places read the key: `auth.resolve_key()` and the legacy `/v0` shim, which skips it.", at=sub["last"]))
    return dict(provider=tool_, name=names[tool_], session=t.get("session", ""), status="", title=t.get("title", ""),
                messages=msgs, subagents=t.get("subagents", []), limit=t.get("limit", "") if not subagent else "",
                partial=t.get("partial", False), source="demo", can_fork=tool_ in ("claude", "codex"), total=len(msgs))


def markdown(pid):
    c = conversation(pid)
    lines = ["# " + (c["title"] or "Session") + " · " + c["name"], ""]
    for m in c["messages"]:
        lines += ["## User" if m["role"] == "user" else "### " + c["name"] if m["role"] == "agent" else "-", "", m["text"], ""]
    return "\n".join(lines)


def reply_later(pid, text):
    def run():
        time.sleep(2.5)
        with _lock:
            talk = _talk.setdefault(pid, dict(messages=[], subagents=[]))
            talk["messages"].append(tool("Read: README.md", time.time()))
            talk["messages"].append(dict(role="agent", text="On it. (This is the demo server: replies are made up.)", at=time.time()))
            row = next((x for x in _sessions if x[0] == pid), None)
        if row:
            events.emit("finished", pid=pid, provider=row[1], cwd=f"{HOME}/{row[2]}", tmux=row[5],
                        title=_talk.get(pid, {}).get("title", ""), text="On it. (This is the demo server: replies are made up.)", worked=3)
    threading.Thread(target=run, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json", headers=None):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def authed(self):
        return self.headers.get("Authorization", "") == "Bearer " + KEY

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path, q = url.path, {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        if path in ASSETS:
            name, mime = ASSETS[path]
            return self.reply(200, (WEB / name).read_bytes(), mime)
        if path.startswith("/dl/"):
            parts = path.split("/")
            if parts[2] == "export":
                return self.reply(200, markdown(int(parts[3])).encode(), "text/markdown",
                                  {"Content-Disposition": "attachment; filename=conversation.md"})
            item = next((i for i in _inbox if i["id"] == parts[3]), None)
            if not item:
                return self.reply(404, "Unknown file")
            body = png() if item["mime"] == "image/png" else b"# Rate limits\n\n60 requests a minute per key.\n"
            inline = q.get("inline") == "1" and item["mime"] == "image/png"
            return self.reply(200, body, item["mime"] if inline else "application/octet-stream",
                              {"Content-Disposition": ("inline" if inline else "attachment") + "; filename=" + item["name"]})
        if not path.startswith("/api/"):
            return self.reply(404, "Unknown endpoint")
        if not self.authed():
            return self.reply(401, "Use the key: demo")
        if path == "/api/sessions":
            return self.reply(200, snapshot("operator"))
        if path == "/api/events":
            try:
                seq = int(q.get("since", "0"))
            except ValueError:
                seq = 0
            return self.reply(200, events.since(seq, q.get("boot", "")))
        if path == "/api/inbox":
            with _lock:
                return self.reply(200, dict(items=[dict(i, url=link(i)) for i in _inbox]))
        pid = int(q.get("pid", "0") or 0)
        if path == "/api/conversation":
            with _lock:
                c = conversation(pid, q.get("subagent", ""))
            return self.reply(200, c) if c else self.reply(404, "Unknown subagent")
        if path == "/api/screen":
            return self.reply(200, dict(text=SCREEN))
        if path == "/api/export":
            return self.reply(200, dict(url="/dl/export/%d/0/demo/conversation.md" % pid))
        self.reply(404, "Unknown endpoint")

    def do_POST(self):
        if not self.authed():
            return self.reply(401, "Use the key: demo")
        try:
            data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", "0")), 256 << 10)))
        except ValueError:
            return self.reply(400, "Invalid request")
        with _lock:
            if self.path in ("/api/start", "/api/handoff") and data.get("provider") in ("claude", "codex", "gemini", "agy"):
                tool_ = data["provider"]
                if self.path == "/api/handoff":
                    src = next((s for s in _sessions if s[0] == data.get("pid")), None)
                    folder = src[2] if src else "Desktop"
                    first = "Read .idlebeat/handoff-demo.md and carry on with the user's last request."
                else:
                    folder = str(data.get("cwd") or "~/Desktop").replace("~/", "").strip("/") or "Desktop"
                    first = data.get("prompt") or ""
                name = tool_ + "-" + secrets.token_hex(3)
                pid = 60000 + len(_sessions)
                _sessions.append([pid, tool_, folder, "tmux", "interactive", name, True, True,
                                  -(time.time() - _started), 150, .6])
                _talk[pid] = dict(messages=[dict(role="user", text=first, at=time.time())] if first else [], subagents=[])
                return self.reply(200, {"ok": True, "name": name, "cwd": f"{HOME}/{folder}"})
            if self.path == "/api/stop":
                before = len(_sessions)
                _sessions[:] = [s for s in _sessions if not (s[6] and s[5] == data.get("name"))]
                return self.reply(200 if len(_sessions) < before else 404, {"ok": True} if len(_sessions) < before else "Unknown managed session")
            if self.path == "/api/send" and isinstance(data.get("text"), str):
                pid = data.get("pid")
                _talk.setdefault(pid, dict(messages=[], subagents=[]))["messages"].append(dict(role="user", text=data["text"], at=time.time()))
                reply_later(pid, data["text"])
                return self.reply(200, {"ok": True})
            if self.path == "/api/keys":
                return self.reply(200, {"ok": True})
            if self.path == "/api/inbox/seen":
                for i in _inbox:
                    i["seen"] = True
                return self.reply(200, {"ok": True})
            if self.path == "/api/inbox/delete":
                _inbox[:] = [i for i in _inbox if i["id"] != data.get("id")]
                return self.reply(200, {"ok": True})
        self.reply(400, "Invalid request")


# What the demo's event feed says, one item every EVENT_EVERY seconds, round and round.
# IDLEBEAT_DEMO_EVENTS=<seconds> changes the pace; 0 turns the script off (clean screenshots).
EVENT_EVERY = float(os.environ.get("IDLEBEAT_DEMO_EVENTS", "20"))
SCRIPT = [
    ("finished", 41207, dict(title="rate-limit-orbits", worked=412,
                             text="Done: the limiter has integration tests now. **18 pass**, and `/healthz` is exempt.")),
    ("waiting", 52011, dict(state="waiting", text="I need to run `npm run build` to check the bundle size. Allow it?")),
    ("file", 0, dict(id="1a2b3c4d5e6f7a8b", name="orbit-latency.png", size=48213, sender="agents",
                     text="p95 latency before and after the limiter")),
    ("limit", 41388, dict(text="You've hit your usage limit. Try again at 4:10 PM.")),
    ("finished", 53120, dict(worked=95, text="The tiles bounce 4 px over 180 ms when a plant levels up.")),
    ("note", 0, dict(id="2b3c4d5e6f7a8b9c", sender="agents", text="The integration tests are running; I'll send the report when they finish.")),
]


def narrate():
    step = 0
    while True:
        time.sleep(EVENT_EVERY)
        kind, pid, extra = SCRIPT[step % len(SCRIPT)]
        row = next((x for x in _sessions if x[0] == pid), None)
        if pid and not row:
            step += 1
            continue
        where = dict(pid=pid, provider=row[1], cwd=f"{HOME}/{row[2]}", tmux=row[5]) if row else {}
        events.emit(kind, **where, **extra)
        step += 1


def serve(port):
    print(f"Idlebeat demo on http://127.0.0.1:{port}/  (key: {KEY})", flush=True)
    if EVENT_EVERY > 0:
        threading.Thread(target=narrate, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
