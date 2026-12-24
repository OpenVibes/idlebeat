#!/usr/bin/env python3
"""The Mac app's helper: the same API as the server, for this Mac, over stdin and stdout.

One request per line, {"id": 1, "path": "/api/history?q=x", "body": null}, and one answer per line,
{"id": 1, "status": 200, "data": ...}. It ends when its stdin closes.

`local.py whoami` prints which agent ran it (see crew.py).
"""
import json
import os
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

os.umask(0o077)


def shell_path():
    """The PATH of the user's own shell: apps opened from Finder get almost none."""
    found = os.environ.get("PATH", "")
    try:
        run = subprocess.run([os.environ.get("SHELL") or "/bin/zsh", "-lic", 'printf "\\n%s" "$PATH"'], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=8)
        found = run.stdout.rsplit("\n", 1)[-1] or found
    except (OSError, subprocess.SubprocessError):
        pass
    extra = [str(Path.home() / p) for p in (".local/bin", ".claude/local", ".opencode/bin", ".bun/bin")] + ["/opt/homebrew/bin", "/usr/local/bin"]
    words = [p for p in found.split(":") if p]
    return ":".join(words + [p for p in extra if p not in words])


def export(api, q):
    """Into Downloads, shown in Finder."""
    if q.get("key"):
        ref = api.history.find(q["key"])
        if not ref:
            raise api.Refused(404, "That session is gone")
        convo = api.conversation.read(ref, limit=None)
    else:
        row = api.sessions.find(q.get("pid"))
        if not row:
            raise api.Refused(404, "That session has ended")
        convo = dict(api.conversation.of(row, limit=None), cwd=row["cwd"])
    name = api.export_name(convo["provider"], convo["cwd"])
    target = Path.home() / "Downloads" / name
    target.write_text(api.conversation.markdown(convo))
    subprocess.run(["/usr/bin/open", "-R", str(target)], check=False)
    return dict(path=str(target))


def answer(api, path, body):
    """(status, data) for one request of the app."""
    url = urllib.parse.urlsplit(path)
    q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
    try:
        if body is None:
            if url.path == "/api/sessions":
                return 200, api.dashboard(("This Mac", "operator"))
            if url.path == "/api/export":
                return 200, export(api, q)
            if url.path in api.GET:
                return 200, api.GET[url.path](q)
        elif url.path in api.POST and isinstance(body, dict):
            return 200, api.POST[url.path](body)
        return 404, "Unknown endpoint"
    except api.Refused as e:
        return e.code, e.why
    except Exception as e:
        print("%s: %s" % (path, e), file=sys.stderr)
        return 500, "Something went wrong on this Mac: " + str(e)[:200]


def whoami():
    """The agent that ran this command, as a link for the hierarchy: for scripts that start agents on other computers."""
    import crew
    import terminal
    print(crew.whoami(terminal.rows()))


def main():
    os.environ["PATH"] = shell_path()
    import agents
    import api
    import terminal
    agents.base.asking = True
    api.sessions = terminal
    lock = threading.Lock()
    out, sys.stdout = sys.stdout, sys.stderr   # only answers go to stdout

    def serve(line):
        try:
            request = json.loads(line)
            status, data = answer(api, request["path"], request.get("body"))
            reply = json.dumps(dict(id=request["id"], status=status, data=data))
        except (ValueError, KeyError, TypeError):
            return
        with lock:
            out.write(reply + "\n")
            out.flush()

    for line in sys.stdin:
        threading.Thread(target=serve, args=(line,), daemon=True).start()


if __name__ == "__main__":
    whoami() if sys.argv[1:] == ["whoami"] else main()
