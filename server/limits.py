"""How much of an agent's usage limit is left, and whose account it runs on.

Two sources:

  the CLIs' own files   what Claude Code and Codex last wrote down. Free, but only as fresh as the CLI's last answer
  Juice                 reads every CLI's limit on every computer (https://juice.servewell.site). Optional: connect it
                        with its address and a read-only key, and it wins over the files

A glass is one agent CLI's limit on one computer: dict(agent, account, plan, at, source, error, windows).
A window is dict(title, minutes, left in percent, resets_at).
"""
import ipaddress
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import agents
import state
from launch import Refused
from transcript import iso

EVERY = 60             # seconds between two looks at Juice, and at the files
OLD = 45 * 60          # an answer older than this is shown as old
KINDS = {"antigravity": "agy"}   # where Juice's word for a CLI isn't ours

_lock = threading.Lock()
_files = dict(at=0.0, glasses=[], accounts={})
_juice = dict(at=0.0, asking=False, computers=[], error="", good=0.0)


class _Stay(urllib.request.HTTPRedirectHandler):
    """The key belongs to one address: never follow it elsewhere."""

    def redirect_request(self, *args):
        return None


_open = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)


# ---------------------------------------------------------------- the CLIs' own files

def _read_files():
    if time.time() - _files["at"] < EVERY:
        return _files
    glasses, accounts = [], {}
    for agent in agents.BUILTIN:
        try:
            accounts.update(agent.accounts())
            found = agent.limits()
        except (OSError, ValueError, TypeError, AttributeError) as e:   # another version of the CLI may write something else
            print("limits of %s: %s" % (agent.id, e))
            continue
        if found:
            glasses.append(dict(agent=agent.id, account=found["account"], plan=found["plan"], at=found["at"], source="cli", error="",
                                windows=[dict(title=w["title"], minutes=w["minutes"], left=max(0, min(100, 100 - w["used"])), resets_at=w["resets_at"])
                                         for w in found["windows"]]))
    _files.update(at=time.time(), glasses=glasses, accounts=accounts)
    return _files


def own():
    return list(_read_files()["glasses"])


def accounts():
    return dict(_read_files()["accounts"])


def clean(glass):
    """A glass another computer sent, or None."""
    if not isinstance(glass, dict) or not isinstance(glass.get("agent"), str) or not isinstance(glass.get("windows"), list):
        return None

    def text(value, most):
        return value[:most] if isinstance(value, str) else ""

    def real(value):
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e13 else 0
    windows = [dict(title=text(w.get("title"), 60), minutes=real(w.get("minutes")), left=max(0, min(100, real(w.get("left")))), resets_at=real(w.get("resets_at")))
               for w in glass["windows"][:12] if isinstance(w, dict)]
    return dict(agent=glass["agent"][:40], account=text(glass.get("account"), 120), plan=text(glass.get("plan"), 60), at=real(glass.get("at")), source="cli",
                error="", windows=windows)


# ---------------------------------------------------------------- Juice

def _shelf(url, key):
    request = urllib.request.Request(url + "/api/v1/shelf", headers={"Authorization": "Bearer " + key, "Accept": "application/json", "X-Juice-Client": "api"})
    with _open.open(request, timeout=8) as answer:
        found = json.loads(answer.read(4 << 20))
    if not isinstance(found, dict) or not isinstance(found.get("computers"), list):
        raise ValueError("not Juice")
    return [_computer(c) for c in found["computers"] if isinstance(c, dict)]


def _computer(c):
    glasses = []
    for g in c.get("glasses") or []:
        if not isinstance(g, dict) or g.get("hidden") or g.get("installed") is False:
            continue
        windows = [dict(title=str(w.get("title") or ""), minutes=w.get("window_minutes") or 0, left=float(w.get("percent_left") or 0), resets_at=iso(w.get("resets_at")) or 0)
                   for w in g.get("windows") or [] if isinstance(w, dict)]
        if windows or g.get("error"):
            glasses.append(dict(agent=KINDS.get(g.get("kind"), g.get("kind") or ""), account=g.get("account") or "", plan=g.get("plan") or "",
                                at=iso(g.get("fetched_at")) or 0, source="juice", error=str(g.get("error") or "")[:200], windows=windows))
    return dict(name=str(c.get("name") or ""), os=str(c.get("os") or ""), glasses=glasses)


def why(e):
    if isinstance(e, urllib.error.HTTPError):
        return "Juice didn't accept the key" if e.code in (401, 403) else "Juice answered with an error (%d)" % e.code
    return "Can't reach Juice" if isinstance(e, OSError) else "That address isn't a Juice server"


def connect(url, key):
    """Try the address and key, then keep them. An empty address disconnects."""
    if not url and not key:
        state.setting("juice_url", "")
        state.setting("juice_key", "")
        _juice.update(at=0.0, computers=[], error="", good=0.0)
        return dict(ok=True)
    if not isinstance(url, str) or not isinstance(key, str) or not re.fullmatch(r"[\x21-\x7e]{8,200}", key.strip()):
        raise Refused(400, "Give Juice's address and a key from its settings")
    url = url.strip().rstrip("/")
    url = url if "://" in url else "http://" + url
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.path or parts.query:
        raise Refused(400, "The address looks like http://100.x.y.z:8980")
    if parts.scheme == "http" and not private(parts.hostname):
        raise Refused(400, "Over plain http, Juice has to be on this computer or in your tailnet: the key would travel in the open")
    try:
        found = _shelf(url, key.strip())
    except (OSError, ValueError, TypeError, AttributeError) as e:
        raise Refused(400, why(e))
    state.setting("juice_url", url)
    state.setting("juice_key", key.strip())
    _juice.update(at=time.time(), computers=found, error="", good=time.time())
    return dict(ok=True, computers=[c["name"] for c in found])


def private(host):
    if host == "localhost" or host.endswith(".ts.net"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address in ipaddress.ip_network("100.64.0.0/10" if address.version == 4 else "fd7a:115c:a1e0::/48")


def _ask(url, key):
    try:
        _juice.update(computers=_shelf(url, key), error="", good=time.time())
    except (OSError, ValueError, TypeError, AttributeError) as e:
        _juice["error"] = why(e)
    finally:
        _juice.update(at=time.time(), asking=False)


def link():
    """What the apps show about the connection. Never the key."""
    url = state.setting("juice_url")
    return dict(connected=bool(url), url=url, error=_juice["error"] if url else "")


def computers():
    """What Juice said last. Asks again in the background when that is a while ago."""
    url, key = state.setting("juice_url"), state.setting("juice_key")
    if not url or not key:
        return []
    with _lock:
        begin = not _juice["asking"] and time.time() - _juice["at"] > EVERY
        _juice["asking"] = _juice["asking"] or begin
    if begin:
        threading.Thread(target=_ask, args=(url, key), daemon=True).start()
    return _juice["computers"]


# ---------------------------------------------------------------- putting them together

def same(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def match(device, found, taken=()):
    """Juice's name for one of our computers: the same name, one inside the other, or the only one with that system."""
    mine, left = same(device["name"]), [c for c in found if c["name"] not in taken]
    for test in (lambda c: same(c["name"]) == mine, lambda c: same(c["name"]) and (same(c["name"]) in mine or mine in same(c["name"]))):
        hit = next((c for c in left if test(c)), None)
        if hit:
            return hit
    alike = [c for c in left if c["os"][:3] == device["os"][:3]]
    return alike[0] if len(alike) == 1 else None


def settle(devices):
    """Give every device its glasses: Juice's where it has them, else the CLIs' own."""
    found, taken = computers(), set()
    for d in devices:
        hit = match(d, found, taken)
        if hit:
            taken.add(hit["name"])
            theirs = [g for g in hit["glasses"] if g["windows"]]
            d["glasses"] = theirs + [g for g in d["glasses"] if g["agent"] not in {t["agent"] for t in theirs}]
            if not state.setting("device_name"):
                d["name"] = hit["name"] or d["name"]
        d["glasses"] = [dict(g, **reading(g)) for g in d["glasses"]]


def reading(glass):
    """The window that runs out first is the one that counts. One whose reset has passed is full again."""
    now = time.time()
    windows = [dict(w, left=100.0, resets_at=0) if 0 < w["resets_at"] < now else w for w in glass["windows"]]
    tight = min(windows, key=lambda w: w["left"]) if windows else None
    return dict(windows=windows, left=tight["left"] if tight else 0, window=tight["title"] if tight else "", resets_at=tight["resets_at"] if tight else 0,
                old=now - glass["at"] > OLD)


def told(said):
    """A limit an agent gave itself: dict(left, window, resets_at, at)."""
    glass = dict(at=said["at"], windows=[dict(title=said["window"] or "Limit", minutes=0, left=said["left"], resets_at=said["resets_at"])])
    return dict(reading(glass), at=said["at"], source="agent")


def names():
    """What the user calls accounts that only have a number."""
    try:
        found = json.loads(state.setting("account_names") or "{}")
    except ValueError:
        found = {}
    return found if isinstance(found, dict) else {}


def rename(ident, label):
    if not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9_-]{4,80}", ident) or not isinstance(label, str):
        raise Refused(400, "Unknown account")
    kept = names()
    kept[ident] = " ".join(label.split())[:120]
    state.setting("account_names", json.dumps({k: v for k, v in kept.items() if v}))
    return dict(ok=True)


def of(node, devices):
    """(account, limit) of an agent. The limit is None when no source knows this account's."""
    known = {k: v for d in devices for k, v in (d.get("accounts") or {}).items()}
    known.update(names())
    who = node.get("account") or {}
    ident, label, plan = who.get("id") or "", who.get("label") or known.get(who.get("id") or "", ""), who.get("plan") or ""
    here = [g for d in devices if d["id"] == node["device"] for g in d["glasses"] if g["agent"] == node["agent"]]
    glass = next((g for g in here if not ident or not g["account"] or g["account"].lower() == label.lower()), None)
    if glass and ident and not label:   # signed in as somebody, but nobody knows who: this glass may be another account's
        glass = None
    if not glass and label:
        glass = next((g for d in devices for g in d["glasses"] if g["agent"] == node["agent"] and g["account"].lower() == label.lower()), None)
    if glass:
        label, plan = label or glass["account"], glass["plan"] or plan
    account = dict(id=ident, label=label, plan=plan)
    keep = ("left", "window", "resets_at", "windows", "at", "old", "source")
    return account, {k: glass[k] for k in keep} if glass and glass["windows"] else None


def reset():
    """For tests."""
    _files.update(at=0.0, glasses=[], accounts={})
    _juice.update(at=0.0, asking=False, computers=[], error="", good=0.0)
