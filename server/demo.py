"""Demo server: the real dashboard with made-up sessions, for trying the UI and for screenshots.

    python3 server/manager.py demo [--port 8841]

Binds 127.0.0.1 only. Sign in with the key `demo`. Nothing here touches the real machine:
sessions are invented and "New session" / "Stop" only change this in-memory list.
"""
import json
import random
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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


def snapshot(role):
    now = time.time()
    rows = []
    with _lock:
        for pid, tool, folder, where, mode, tmux, managed, jail, age, mem, share in _sessions:
            # A session is busy in stretches: flip a slow coin per 20-second window.
            window = int((now - _started) / 20)
            busy = random.Random(pid * 7919 + window).random() < share
            cpu = random.uniform(9, 46) if busy else random.uniform(0, 1.5)
            rows.append(dict(pid=pid, parent=1, provider=tool, cwd=f"{HOME}/{folder}", age=int(age + now - _started),
                             terminal=f"/dev/pts/{pid % 9}" if where in ("tmux", "Terminal", "SSH") else "",
                             sandboxed=jail, where=where, mode=mode, cpu=round(cpu, 1), rss=mem << 20,
                             active=cpu >= 5, tmux=tmux, managed=managed))
    rows.sort(key=lambda r: r["age"])
    return dict(host="demo-server", account="demo", role=role, os="linux", home=HOME,
                tools=["claude", "codex", "gemini", "agy"], sessions=rows)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def authed(self):
        return self.headers.get("Authorization", "") == "Bearer " + KEY

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ASSETS:
            name, mime = ASSETS[path]
            return self.reply(200, (WEB / name).read_bytes(), mime)
        if path != "/api/sessions":
            return self.reply(404, "Unknown endpoint")
        if not self.authed():
            return self.reply(401, "Use the key: demo")
        self.reply(200, snapshot("operator"))

    def do_POST(self):
        if not self.authed():
            return self.reply(401, "Use the key: demo")
        try:
            data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", "0")), 4096)))
        except ValueError:
            return self.reply(400, "Invalid request")
        with _lock:
            if self.path == "/api/start" and data.get("provider") in ("claude", "codex", "gemini", "agy"):
                tool = data["provider"]
                folder = str(data.get("cwd") or "~/Desktop").replace("~/", "").strip("/") or "Desktop"
                name = tool + "-" + secrets.token_hex(3)
                _sessions.append([60000 + len(_sessions), tool, folder, "tmux", "interactive", name, True, True,
                                  -(time.time() - _started), 150, .6])
                return self.reply(200, {"ok": True, "name": name, "cwd": f"{HOME}/{folder}"})
            if self.path == "/api/stop":
                before = len(_sessions)
                _sessions[:] = [s for s in _sessions if not (s[6] and s[5] == data.get("name"))]
                return self.reply(200 if len(_sessions) < before else 404, {"ok": True} if len(_sessions) < before else "Unknown managed session")
        self.reply(400, "Invalid request")


def serve(port):
    print(f"Agent Manager demo on http://127.0.0.1:{port}/  (key: {KEY})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
