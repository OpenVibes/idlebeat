"""The same questions as sessions.py, answered for a Mac: sessions run in Terminal windows, so Idlebeat can list, read
and start them, but not type into them."""
import os
import secrets
import shlex
import subprocess

import agents
import state
from discovery import inventory, mac
from launch import Refused

LOCAL = True


def rows():
    return [dict(r, tmux="", managed=False) for r in inventory(mac())]


def find(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    return next((r for r in rows() if r["pid"] == pid), None)


def fork_of(row):
    return ""


def status(row):
    agent = agents.get(row.get("provider"))
    return agent.status(row) if agent else None


def start(plan):
    """Open a Terminal window with the session. Through a script file: a terminal takes no line over 1 KB."""
    agent = plan.agent
    typed = plan.prompt if agent.types_prompt() else ""
    argv = agent.argv(prompt="" if typed else plan.prompt, resume=plan.resume, fork=plan.fork, model=plan.model, effort=plan.effort)
    folder = state.folder() / "launch"
    folder.mkdir(mode=0o700, exist_ok=True)
    script = folder / (secrets.token_hex(6) + ".sh")
    script.write_text("rm -f %s\ncd %s && exec %s\n" % (shlex.quote(str(script)), shlex.quote(str(plan.folder)), " ".join(map(shlex.quote, argv))))
    os.chmod(script, 0o600)
    line = "/bin/sh " + shlex.quote(str(script))
    run = subprocess.run(["/usr/bin/osascript", "-e", "on run argv", "-e", 'tell application "Terminal" to do script (item 1 of argv)',
                          "-e", 'tell application "Terminal" to activate', "-e", "end run", line], capture_output=True, text=True, timeout=60)
    if run.returncode:
        script.unlink()
        raise Refused(409, "Terminal didn't open. Allow Idlebeat to control Terminal in System Settings → Privacy & Security → Automation.")
    plan.copy = typed
    return ""


def _no(*args, **kwargs):
    raise Refused(409, "On a Mac, sessions run in Terminal windows: do this in the window itself")


stop = restart = compact_here = press = screen = type_text = _no
