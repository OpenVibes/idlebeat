"""Showing this Mac in a server's hierarchy: while the Mac app is open, it sends the server what runs here.

Only what the hierarchy draws goes out: which agents run, in which folder, on which account, their titles, newest prompt and state.
Never a conversation. The user turns it on per server in the Mac app.
"""
import json
import sys
import threading
import urllib.request

import crew
import limits

EVERY = 10

_to = []
_wake = threading.Event()
_thread = None
_said = {}             # server -> what went wrong last


def to(servers, scan):
    """Start (or stop) sending to these servers: [dict(url, key)]."""
    global _thread
    _to[:] = [s for s in servers if isinstance(s, dict) and s.get("key") and str(s.get("url", "")).startswith(("http://", "https://"))][:8]
    for gone in set(_said) - {s["url"] for s in _to}:
        del _said[gone]
    if _to and not _thread:
        _thread = threading.Thread(target=_run, args=(scan,), daemon=True)
        _thread.start()
    _wake.set()
    return dict(ok=True, servers=len(_to))


def about():
    return [dict(url=s["url"], error=_said.get(s["url"], "")) for s in _to]


def _run(scan):
    while True:
        if _to:
            try:
                scan()
                body = json.dumps(crew.report()).encode()
            except Exception as e:   # never let one bad scan stop the reports
                print("share: %s" % e, file=sys.stderr)
            else:
                for server in list(_to):
                    _send(server, body)
        _wake.wait(EVERY if _to else 3600)
        _wake.clear()


def _send(server, body):
    request = urllib.request.Request(server["url"].rstrip("/") + "/api/crew/report", data=body,
                                     headers={"Authorization": "Bearer " + server["key"], "Content-Type": "application/json"})
    try:
        with limits._open.open(request, timeout=8) as answer:
            answer.read(1000)
        _said[server["url"]] = ""
    except (OSError, ValueError) as e:
        code = getattr(e, "code", 0)
        _said[server["url"]] = {401: "The server doesn't accept this Mac's key", 403: "This needs an operator key",
                                404: "The server runs an older Idlebeat"}.get(code, "Can't reach the server")
