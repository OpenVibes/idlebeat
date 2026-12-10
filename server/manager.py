#!/usr/bin/env python3
"""Idlebeat's command line: run the service, manage account keys, register the MCP server.

  discovery.py      which agent processes run on this computer
  agents/           one adapter per agent CLI, plus the ones added in the app
  conversation.py   what a session said, its model and its context
  history.py        the sessions that have ended
  sessions.py       starting, switching, typing into and stopping sessions in tmux
  compact.py        compacting a session with any agent
  api.py            the HTTP API and the dashboard
"""
import argparse
import ipaddress
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

import agents
import api
import compact
import conversation
import events
import sessions
import state
from discovery import output


def turn_detail(row):
    """The last reply and any usage-limit message, for a notification when a turn ends."""
    convo = conversation.of(row)
    replies = [m for m in convo.get("messages", []) if m.get("role") == "agent" and m.get("text")]
    last = replies[-1] if replies else {}
    return dict(text=last.get("text", "")[:600], at=last.get("at") or 0, limit=convo.get("limit") or "",
                title=convo.get("title") or "")


def watch(interval=5):
    """Scan the sessions in the background and record what changed (see events.py)."""
    watcher = events.Watcher(status=sessions.status, detail=turn_detail, stamp=sessions.stamp)
    while True:
        try:
            found, summaries = sessions.rows(), compact.writing()
            watcher.observe([r for r in found if r["mode"] != "headless" or (r["provider"], r["cwd"]) not in summaries])
            sessions.keep_screens(found)
        except Exception as e:   # never let one bad scan stop the feed
            print("watch: %s" % e, file=sys.stderr)
        time.sleep(interval)


def mcp_setup(name):
    """Make an agent key and register Idlebeat's MCP server with every CLI installed here."""
    addr = output("tailscale", "ip", "-4")
    url = "http://%s:8840/mcp" % addr
    key = secrets.token_urlsafe(32)
    with state.database() as db:
        db.execute("INSERT OR REPLACE INTO accounts VALUES (?,?,?)", (name, "agent", state.digest(key)))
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
    cli = argparse.ArgumentParser(description="Idlebeat: the agents running on this computer, from your phone.")
    sub = cli.add_subparsers(dest="command", required=True)
    issue = sub.add_parser("account", help="Create or rotate an account key")
    issue.add_argument("name")
    issue.add_argument("--if-new", action="store_true", help="Keep existing credentials")
    issue.add_argument("--role", choices=api.ROLES, default="viewer")
    issue.add_argument("--link", action="store_true", help="Also print an idlebeat:// link that adds this server to the phone app")
    sub.add_parser("revoke").add_argument("name")
    setup = sub.add_parser("mcp-setup", help="Register Idlebeat's MCP server (send files to the app) with the CLIs here")
    setup.add_argument("--name", default="agents")
    allow = sub.add_parser("custom-agents", help="Allow adding agent CLIs from the app on a server without agent-jail")
    allow.add_argument("value", choices=("on", "off"))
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
    if args.command == "custom-agents":
        state.setting("custom_agents", args.value)
        return print("Adding agents from the app is %s." % args.value)
    with state.database() as db:
        if args.command == "account":
            key = secrets.token_urlsafe(32)
            statement = "INSERT OR IGNORE" if args.if_new else "INSERT OR REPLACE"
            changed = db.execute(statement + " INTO accounts VALUES (?,?,?)", (args.name, args.role, state.digest(key)))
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
        threading.Thread(target=agents.catalog, daemon=True).start()   # ask the slow CLIs for their models now
        ThreadingHTTPServer((addr, args.port), api.Handler).serve_forever()


if __name__ == "__main__":
    main()
