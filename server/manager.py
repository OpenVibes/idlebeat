#!/usr/bin/env python3
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from discovery import TOOLS, installed, inventory, linux, output

STATE = Path.home() / ".local/state/idlebeat"
OLD_STATE = Path.home() / ".local/state/agent-manager"   # before the rename to Idlebeat (0.3.0)
WEB = Path(__file__).resolve().parents[1] / "web"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/icon.svg": ("icon.svg", "image/svg+xml")}


def database():
    if not STATE.exists() and OLD_STATE.is_dir() and STATE.parent == OLD_STATE.parent:
        OLD_STATE.rename(STATE)   # keep accounts and keys from 0.2.x
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(STATE / "accounts.db")
    db.execute("CREATE TABLE IF NOT EXISTS accounts (name TEXT PRIMARY KEY, role TEXT, digest TEXT UNIQUE)")
    db.execute("CREATE TABLE IF NOT EXISTS managed (name TEXT PRIMARY KEY)")
    return db


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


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


def dashboard(account):
    rows = inventory(linux())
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
    for row in rows:
        row["tmux"] = panes.get(row["terminal"], "")
        row["managed"] = row["tmux"] in owned
        if row["tmux"]:
            row["where"] = "tmux"
    home = str(Path.home())
    return dict(host=socket.gethostname(), account=account[0], role=account[1], os="linux", home=home,
                tools=installed(), sessions=rows)


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, data, mime="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def account(self):
        scheme, _, key = self.headers.get("Authorization", "").partition(" ")
        if scheme == "Bearer" and key:
            with database() as db:
                return db.execute("SELECT name,role FROM accounts WHERE digest=?", (digest(key),)).fetchone()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ASSETS:
            name, mime = ASSETS[path]
            return self.reply(200, (WEB / name).read_bytes(), mime)
        if path != "/api/sessions":
            return self.reply(404, "Unknown endpoint")
        account = self.account()
        if not account:
            return self.reply(401, "Enter a valid account key")
        try:
            self.reply(200, dashboard(account))
        except (OSError, subprocess.SubprocessError):
            self.reply(503, "Inventory unavailable. Check procfs and tmux on the server.")

    def do_POST(self):
        account = self.account()
        if not account:
            return self.reply(401, "Sign in first")
        if account[1] != "operator":
            return self.reply(403, "Operator access required")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                return self.reply(400, "Invalid request size")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                return self.reply(400, "Expected an object")
            with database() as db:
                if self.path == "/api/start":
                    tool = data.get("provider")
                    if tool not in TOOLS or not shutil.which(tool):
                        return self.reply(400, "CLI unavailable on server PATH")
                    folder = launch_folder(data.get("cwd"))
                    if not folder:
                        return self.reply(400, "Folder must be an existing folder in the server account's home")
                    name = tool + "-" + secrets.token_hex(3)
                    tmux("new-session", "-d", "-s", name, "-c", str(folder), shlex.quote(shutil.which(tool)))
                    db.execute("INSERT INTO managed VALUES (?)", (name,))
                    started = {"ok": True, "name": name, "cwd": str(folder)}
                elif self.path == "/api/stop":
                    name = data.get("name")
                    if not isinstance(name, str) or not db.execute("SELECT 1 FROM managed WHERE name=?", (name,)).fetchone():
                        return self.reply(404, "Unknown managed session")
                    tmux("kill-session", "-t", "=" + name)
                    db.execute("DELETE FROM managed WHERE name=?", (name,))
                else:
                    return self.reply(404, "Unknown endpoint")
            self.reply(200, started if self.path == "/api/start" else {"ok": True})
        except (ValueError, TypeError):
            self.reply(400, "Invalid request")
        except (OSError, subprocess.SubprocessError, sqlite3.Error):
            self.reply(409, "Session operation failed. Refresh and check the server.")


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    sub = cli.add_subparsers(dest="command", required=True)
    issue = sub.add_parser("account", help="Create or rotate an account key")
    issue.add_argument("name")
    issue.add_argument("--if-new", action="store_true", help="Keep existing credentials")
    issue.add_argument("--role", choices=["viewer", "operator"], default="viewer")
    sub.add_parser("revoke").add_argument("name")
    demo = sub.add_parser("demo", help="Run the dashboard with made-up sessions on 127.0.0.1")
    demo.add_argument("--port", type=int, default=8841)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8840)
    args = cli.parse_args()
    if args.command == "demo":
        import demo as demo_server
        return demo_server.serve(args.port)
    with database() as db:
        if args.command == "account":
            key = secrets.token_urlsafe(32)
            statement = "INSERT OR IGNORE" if args.if_new else "INSERT OR REPLACE"
            changed = db.execute(statement + " INTO accounts VALUES (?,?,?)", (args.name, args.role, digest(key)))
            if changed.rowcount:
                print(key)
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
        ThreadingHTTPServer((addr, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
