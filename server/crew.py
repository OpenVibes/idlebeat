"""Who started whom: the agents of all your computers as one tree.

A node is a running session, a subagent inside one, or a job one agent handed to another. Its boss is found by itself where
that is possible (the agent whose process started it, the session a desktop app opened it from, the session a subagent belongs to)
and told by scripts and agents where it isn't (over SSH, through tmux, on another computer): see `add`.

Nodes are named by what is known about them, so that whoever writes a link can use what they have:

  claude:5f0c…      the CLI's own conversation, the same on every computer
  tmux:name@device  the tmux session it runs in
  pid:123@device    its process

What is linked is written down, so a tree still shows who finished and who went down after their processes are gone.
Other computers send what runs on them (see share.py); nobody has to be reachable from here.

Agents can also keep their own part of the tree (see team.py): what one says about itself or its team is a record's `said`.
Where the agent is seen running, what is seen counts. Where it isn't, its word does, for as long as it said it would.
"""
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time

import agents
import conversation
import events
import limits
import state
from launch import Refused

HOLD = events.HOLD
QUIET = 45             # a computer that hasn't reported for this long is offline
GONE = 20              # a session unseen for this long has ended
STARTUP = 90           # a job that never showed up by then never started
KEEP = 36 * 3600       # finished trees are forgotten after this
SUBS_FOR = 30 * 60     # finished subagents stay this long
MAX_NODES = 400
WORD = 30              # minutes an agent's own word counts, unless it asks for more
LOST = 3600            # working by its own word, and silent for at least this long after that: it went down
RESTED = 12 * 3600     # idle or waiting by its own word: ended after this
OVER = ("done", "failed", "down", "ended")
RECORD = ("id", "aliases", "boss", "name", "role", "task", "note", "last", "created", "ended", "result", "job", "pinned", "said")
REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.:@/+-]{2,200}$")

_lock = threading.RLock()
_local = []            # this computer's nodes, from the last scan
_scanned = 0.0
_remote = {}           # device id -> dict(at, device, nodes, glasses, accounts)
_busy = {}             # pid -> when it was last seen working (CLIs judged by CPU)
_seen = {}             # record id -> when its node was last seen (or when this process first looked for it)
_met = {}              # record id -> when its node really was seen running
_recalled = False


# ---------------------------------------------------------------- this computer

def here():
    """This computer's own id: made once, so renaming the computer doesn't break the tree."""
    found = state.setting("device")
    return found or state.setting("device", secrets.token_hex(4))


def device():
    host = socket.gethostname().split(".")[0]
    return dict(id=here(), name=state.setting("device_name") or host, os="mac" if sys.platform == "darwin" else "linux", host=host)


def rename(name):
    """What this computer is called. An empty name goes back to the hostname (or Juice's name for it)."""
    state.setting("device_name", " ".join(name.split())[:40])


def full(ref, on=""):
    """A link as it is stored: tmux and pid links belong to one computer, this one unless they (or `on`, a computer's id) say otherwise."""
    ref = (ref or "").strip() if isinstance(ref, str) else ""
    if not ref:
        return ""
    if not REF.match(ref) or ":" not in ref:
        raise Refused(400, "Name an agent like claude:<session id>, tmux:<name> or pid:<number>")
    return ref + "@" + (on or here()) if ref.startswith(("tmux:", "pid:")) and "@" not in ref else ref


def aliases_of(row, look):
    found = [look["key"]] if look.get("key") else []
    pane = row.get("tmux") or row.get("pane")
    if pane:
        found.append("tmux:%s@%s" % (pane, here()))
    return found + ["pid:%d@%s" % (row["pid"], here())]


def doing(row, word, now):
    """working, waiting (for the user) or idle."""
    if word and word not in ("busy", "idle"):
        return "waiting"
    if word == "busy" or row.get("mode") == "headless":   # a one-shot run works until it exits
        return "working"
    if word == "idle":
        return "idle"
    if row.get("active"):
        _busy[row["pid"]] = now
    return "working" if now - _busy.get(row["pid"], 0) < HOLD else "idle"


def node_of(row, word, now):
    agent, look = agents.get(row["provider"]), conversation.glance(row)
    ref = conversation.ref_of(row)
    names = aliases_of(row, look)
    about, told = agent.about(row, ref) if agent else {}, row.get("told") or {}
    asked = agent.model_name(told["model"]) if agent and told.get("model") else ""
    names += [a for a in about.get("aliases", ()) if a not in names]
    return dict(id=names[0], aliases=names, boss=about.get("boss", ""), kind="session", agent=row["provider"], name=about.get("title") or look["title"],
                role="", task=look["prompt"], note="", model=look["model_name"] or look["model"] or asked, effort=look["effort"] or told.get("effort", ""), state=doing(row, word, now),
                context=look["context"]["percent"], cwd=row["cwd"], where="tmux" if row.get("tmux") else row.get("where") or "", tmux=row.get("tmux") or row.get("pane") or "",
                pid=row["pid"], mode=row["mode"], sandboxed=row["sandboxed"], started=now - row["age"], ended=0,
                account=about.get("account") or {}), agent, ref


def subnodes(node, agent, ref, now):
    out = []
    try:
        found = agent.subagents(ref) if agent and ref else []
    except (OSError, ValueError):
        found = []
    for s in found:
        running, last = s["status"] == "running", s.get("last") or s.get("at") or 0
        if not running and now - last > SUBS_FOR:
            continue
        out.append(dict(id=node["id"] + "/" + s["id"], aliases=[node["id"] + "/" + s["id"]], boss=node["id"], kind="subagent", agent=node["agent"],
                        name=s["description"], role="", task="", note="", model=agent.model_name(s.get("model") or "") or node["model"], effort="",
                        state="working" if running else "done", context=0, cwd=node["cwd"], where="Inside " + (node["name"] or agent.name), tmux="",
                        pid=node["pid"], sub=s["id"], mode="subagent", sandboxed=node["sandboxed"], started=s.get("at") or s.get("started") or last,
                        ended=0 if running else last, account=node["account"]))
    return out


def scan(rows, status, now=None):
    """Turn a scan of this computer's sessions into nodes, and write down what became of the linked ones."""
    global _local, _scanned
    now = time.time() if now is None else now
    found, by_pid, taken = [], {}, set()
    for row in rows:
        node, agent, ref = node_of(row, status(row), now)
        if node["id"] in taken:   # one conversation open twice: two agents all the same
            node["aliases"] = [a for a in node["aliases"] if a not in taken]
            node["id"] = node["aliases"][0]
        taken.update(node["aliases"])
        by_pid[row["pid"]] = node
        found.append((row, node, agent, ref))
    for row, node, _, _ in found:
        if not node["boss"]:
            above = next((by_pid[p] for p in row.get("above", ()) if p in by_pid), None)
            node["boss"] = above["id"] if above else ""
    nodes = []
    for row, node, agent, ref in found:
        nodes += [node] + subnodes(node, agent, ref, now)
    for pid in set(_busy) - set(by_pid):
        del _busy[pid]
    with _lock:
        _local, _scanned = nodes, now
    if any(agent and agent.asks_limit for _, _, agent, _ in found):
        limits.own()
    follow(now)
    return nodes


# ---------------------------------------------------------------- other computers

def words(value, most=200):
    return " ".join(value.split())[:most] if isinstance(value, str) else ""


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e13 else 0


def received(data, now=None):
    """A report of another computer: its name, its nodes, and the limits its CLIs know about."""
    dev, nodes = data.get("device"), data.get("nodes")
    if not isinstance(dev, dict) or not isinstance(nodes, list) or not re.fullmatch(r"[0-9a-f]{8}", str(dev.get("id"))):
        raise Refused(400, "Not a report from Idlebeat")
    if dev["id"] == here():
        raise Refused(409, "That report is about this computer itself")
    clean = []
    for n in nodes[:MAX_NODES]:
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not REF.match(n["id"]):
            continue
        account = n.get("account") if isinstance(n.get("account"), dict) else {}
        clean.append(dict({k: words(n.get(k), 300) for k in ("id", "boss", "kind", "agent", "name", "role", "task", "note", "model", "effort", "state",
                                                               "cwd", "where", "tmux", "mode", "sub")},
                          aliases=[a for a in n.get("aliases") or [] if isinstance(a, str) and REF.match(a)][:8] or [n["id"]],
                          sandboxed=n.get("sandboxed") is True, account={k: words(account.get(k), 120) for k in ("id", "label", "plan")},
                          **{k: number(n.get(k)) for k in ("context", "pid", "started", "ended")}))
    shown = [g for g in (limits.clean(g) for g in (data.get("glasses") or [])[:20]) if g]
    known = data.get("accounts") if isinstance(data.get("accounts"), dict) else {}
    now = time.time() if now is None else now
    with _lock:
        _remote[dev["id"]] = dict(at=now, device=dict(id=dev["id"], name=words(dev.get("name"), 60) or "Computer", os=words(dev.get("os"), 12), host=words(dev.get("host"), 60)),
                                  nodes=clean, glasses=shown, accounts={words(k, 80): words(v, 120) for k, v in list(known.items())[:20]})
        kept = json.dumps(_remote[dev["id"]])
    try:
        file = reports() / (dev["id"] + ".json")
        file.with_suffix(".new").write_text(kept)
        file.with_suffix(".new").replace(file)
    except OSError:
        pass
    follow(now)
    return dict(ok=True)


def reports():
    """The last report of every other computer: so a restart, or `crew list` in a shell, knows them too."""
    path = state.folder() / "crew"
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def recall():
    """Other computers as they last reported, unless this process has heard from them itself."""
    global _recalled
    if _recalled:
        return
    _recalled = True
    for file in reports().glob("*.json"):
        try:
            _remote.setdefault(file.stem, json.loads(file.read_text()))
        except (OSError, ValueError):
            pass


def scanned():
    return _scanned


def report():
    """What this computer sends to the servers it is shown on."""
    with _lock:
        nodes = list(_local)
    return dict(device=device(), nodes=nodes, glasses=limits.own(), accounts=limits.accounts())


# ---------------------------------------------------------------- what is written down

def _db():
    db = state.database()
    db.execute("CREATE TABLE IF NOT EXISTS crew (id TEXT PRIMARY KEY, aliases TEXT, boss TEXT, name TEXT, role TEXT, task TEXT, note TEXT,"
               " last TEXT, created REAL, ended REAL DEFAULT 0, result TEXT DEFAULT '', job INTEGER DEFAULT 0, pinned INTEGER DEFAULT 0, said TEXT)")
    if not any(c[1] == "said" for c in db.execute("PRAGMA table_info(crew)")):   # made before 0.8.0
        db.execute("ALTER TABLE crew ADD COLUMN said TEXT")
    return db


def records():
    with _db() as db:
        found = [dict(zip(RECORD, r)) for r in db.execute("SELECT " + ",".join(RECORD) + " FROM crew ORDER BY created")]
    for r in found:
        r["aliases"], r["last"], r["said"] = json.loads(r["aliases"]), json.loads(r["last"] or "null"), json.loads(r["said"] or "null")
    return found


def save(record):
    with _db() as db:
        db.execute("INSERT OR REPLACE INTO crew (" + ",".join(RECORD) + ") VALUES (" + ",".join("?" * len(RECORD)) + ")",
                   [json.dumps(record[k]) if k in ("aliases", "last", "said") else record[k] for k in RECORD])


def blank(ref, now, **more):
    return dict(dict(id=ref, aliases=[ref], boss="", name="", role="", task="", note="", last=None, created=now, ended=0, result="", job=0, pinned=0, said=None), **more)


def _of(found, ref):
    return next((r for r in found if ref == r["id"] or ref in r["aliases"]), None)


def add(ref, boss=None, name="", role="", task="", job=False):
    """Put an agent in the tree. `job`: it says itself when it is done, so vanishing without a word means it went down."""
    ref = full(ref)
    if not ref:
        raise Refused(400, "Say which agent this is about")
    with _lock:
        found, now = records(), time.time()
        r = _of(found, ref) or blank(ref, now)
        if r["ended"] and job:   # the same name again: a new run
            r.update(ended=0, result="", note="", last=None, created=now)
            unsee(r["id"])
        if boss is not None:
            r["boss"] = full(boss)
            if loops(found, r):
                raise Refused(409, "That would put an agent below itself")
        r.update({k: words(v, n) or r[k] for k, v, n in (("name", name, 120), ("role", role, 40), ("task", task, 400))}, job=int(bool(job) or r["job"]))
        save(r)
    return dict(ok=True, id=r["id"])


def move(ref, boss):
    """The user's own choice of who an agent reports to. It beats what Idlebeat found out."""
    ref = full(ref)
    with _lock:
        found = records()
        r = _of(found, ref) or blank(ref, time.time())
        r.update(boss=full(boss), pinned=1)
        if loops(found, r):
            raise Refused(409, "That would put an agent below itself")
        save(r)
    return dict(ok=True)


def loops(found, record):
    seen, at = {record["id"]}, record
    live = {a: n["boss"] for n in everything() for a in n["aliases"]}
    while at and at["boss"] and len(seen) < 100:
        up = _of(found, at["boss"]) or dict(id=at["boss"], boss=live.get(at["boss"], ""))
        if at["boss"] in record["aliases"] or up["id"] in seen:
            return True
        seen.add(up["id"])
        at = up
    return False


def done(ref, ok=True, note=""):
    """A job says it is over."""
    with _lock:
        r = _of(records(), full(ref))
        if not r:
            raise Refused(404, "No such agent in the hierarchy")
        r.update(ended=time.time(), result="done" if ok else "failed", note=words(note, 400) or r["note"])
        save(r)
    if not ok:
        fell(r, "It stopped with an error" + (": " + r["note"] if r["note"] else "."))
    return dict(ok=True)


def say(ref, note):
    """One line on how it is going."""
    with _lock:
        r = _of(records(), full(ref))
        if not r:
            raise Refused(404, "No such agent in the hierarchy")
        r["note"] = words(note, 400)
        save(r)
    return dict(ok=True)


def forget(ids=(), finished=False):
    """Take agents out of the tree. `finished`: every one that is over."""
    with _lock:
        gone = [r for r in records() if r["id"] in ids or (finished and r["ended"])]
        with _db() as db:
            db.executemany("DELETE FROM crew WHERE id=?", [(r["id"],) for r in gone])
        for r in gone:
            unsee(r["id"])
    return dict(ok=True, gone=len(gone))


def unsee(ident):
    _seen.pop(ident, None)
    _met.pop(ident, None)


def fell(record, text):
    last = record["last"] or record["said"] or {}
    events.emit("down", pid=last.get("pid") or 0, provider=last.get("agent") or "", cwd=last.get("cwd") or "", tmux="",
                title=record["name"] or last.get("name") or "", text=text)


def everything(now=None):
    """Every node that is running now, on any computer that reports."""
    now = time.time() if now is None else now
    with _lock:
        recall()
        out = [dict(n, device=here()) for n in _local]
        for ident, r in _remote.items():
            if now - r["at"] < QUIET:
                out += [dict(n, device=ident) for n in r["nodes"]]
    return out


def reachable(ident, now):
    return ident == here() or now - _remote.get(ident, dict(at=0))["at"] < QUIET


def silent(said, now):
    """At work by its own word, but it hasn't spoken for longer than it said it would."""
    return said["state"] in ("working", "starting") and now - said["at"] > said["every"] * 60


def standing(r, now):
    """The state of an agent that isn't seen running right now and isn't over: by its own word, or by when it was last seen."""
    last, said = r["last"], r["said"]
    if said and not silent(said, now):
        return last["state"] if last and _met.get(r["id"], 0) > said["at"] else said["state"]
    if last:
        return "offline" if said or not reachable(last["device"], now) else last["state"]
    return "offline" if said else "starting"


def lapse(r, now):
    """Nobody sees this agent, so only its own word says that it runs. That doesn't count forever."""
    said, quiet = r["said"], now - r["said"]["at"]
    if said["state"] in ("working", "starting"):
        if quiet > max(3 * said["every"] * 60, LOST):
            r.update(ended=now, result="down")
            save(r)
            fell(r, "No word from it for %s." % ago(quiet))
    elif quiet > RESTED:
        r.update(ended=now, result="ended")
        save(r)


def ago(seconds):
    minutes = max(1, int(seconds // 60))
    return "%d min" % minutes if minutes < 100 else "%d h" % round(minutes / 60)


KEPT = ("agent", "name", "task", "model", "effort", "state", "cwd", "where", "mode", "account", "device", "pid", "sandboxed", "started")


def follow(now):
    """Keep the written tree in step with what runs: new links, what was last seen of each agent, and who is gone."""
    with _lock:
        live = everything(now)
        found = records()
        named = {a: r for r in found for a in r["aliases"] + [r["id"]]}
        bosses = {n["boss"] for n in live if n["boss"] and n["kind"] == "session"} | {r["boss"] for r in found if r["boss"]}
        for n in live:
            if n["kind"] != "session":
                continue
            r = next((named[a] for a in n["aliases"] if a in named), None)
            if not r:
                if not n["boss"] and not bosses & set(n["aliases"]):
                    continue   # works alone: nothing to remember
                r = blank(n["id"], now, boss=n["boss"])
                found.append(r)
            before = json.dumps(r, sort_keys=True)
            r["aliases"] = list(dict.fromkeys(r["aliases"] + n["aliases"]))[-12:]
            if n["boss"] and not r["boss"] and not r["pinned"]:
                r["boss"] = n["boss"]
            r["last"] = {k: n[k] for k in KEPT}
            r["last"]["started"] = round(n["started"] / 10) * 10
            if r["ended"] and (r["result"] in ("down", "ended") or n["state"] in ("working", "waiting") and now - r["ended"] > GONE):
                r.update(ended=0, result="")   # it is back
            named.update({a: r for a in r["aliases"]})
            _seen[r["id"]] = _met[r["id"]] = now
            if json.dumps(r, sort_keys=True) != before:
                save(r)
        for r in found:
            if r["ended"]:
                continue
            seen = _seen.setdefault(r["id"], now if r["last"] else 0)
            if r["said"] and not r["job"] and (not r["last"] or r["said"]["at"] > seen + GONE or not reachable(r["last"]["device"], now)):
                lapse(r, now)
                continue
            if not r["last"]:
                if r["job"] and now - r["created"] > STARTUP:
                    r.update(ended=now, result="down", note=r["note"] or "It never started")
                    save(r)
                    fell(r, "It never started.")
                continue
            if now - seen < GONE or not reachable(r["last"]["device"], now):
                continue
            lost = r["job"] or (r["last"]["state"] == "working" and r["last"]["mode"] != "headless")
            r.update(ended=now, result="down" if lost else "ended")
            save(r)
            if lost:
                fell(r, "It stopped without saying it was done.")
        prune(found, now)


def prune(found, now):
    """Forget trees in which everyone has been finished for a while."""
    top = {}
    for r in found:
        at, seen = r, set()
        while at["boss"] and at["id"] not in seen:
            seen.add(at["id"])
            up = _of(found, at["boss"])
            if not up:
                break
            at = up
        top.setdefault(at["id"], []).append(r)
    old = [r["id"] for tree in top.values() if all(r["ended"] and now - r["ended"] > KEEP for r in tree) for r in tree]
    old += [r["id"] for tree in top.values() for r in tree if not r["ended"] and not r["last"] and not r["said"] and now - r["created"] > KEEP]
    if old:
        with _db() as db:
            db.executemany("DELETE FROM crew WHERE id=?", [(i,) for i in old])


# ---------------------------------------------------------------- for the apps

def tree():
    now = time.time()
    with _lock:
        live, found = everything(now), records()
        others = [dict(r["device"], online=now - r["at"] < QUIET, seen=r["at"], glasses=r["glasses"], accounts=r["accounts"]) for r in _remote.values()]
    devices = [dict(device(), online=True, seen=now, glasses=limits.own(), accounts=limits.accounts())] + sorted(others, key=lambda d: d["name"].lower())
    limits.settle(devices)
    named = {a: r for r in found for a in r["aliases"] + [r["id"]]}
    nodes, shown = [], set()
    helpers = {(n["boss"], n["name"].casefold()) for n in live if n["kind"] == "subagent"}
    for n in live:
        r = next((named[a] for a in n["aliases"] if a in named), None) if n["kind"] == "session" else None
        if r:
            if r["id"] in shown:
                continue
            shown.add(r["id"])
            over = r["result"] if r["ended"] else ""
            n.update(id=r["id"], boss=r["boss"] if r["boss"] or r["pinned"] else n["boss"], name=r["name"] or n["name"], role=r["role"], note=r["note"],
                     task=r["task"] or n["task"], job=bool(r["job"]), aliases=r["aliases"], ended=r["ended"], state=over or n["state"], pinned=bool(r["pinned"]))
            if r["said"]:
                n.update({k: n[k] or r["said"][k] for k in ("model", "effort", "where")})
        nodes.append(n)
    for r in found:
        if r["id"] in shown:
            continue
        said = r["said"]
        if said and said["inside"] and any((a, r["name"].casefold()) in helpers for a in (_of(found, r["boss"]) or dict(aliases=[r["boss"]]))["aliases"]):
            continue   # a subagent its boss told about, and it is seen running too
        last = r["last"] or dict(agent="", name="", task="", model="", effort="", state="", cwd="", where="", mode="", account={}, device="", pid=0,
                                 sandboxed=False, started=r["created"])
        if said:
            last = dict(last, **{k: said[k] for k in ("agent", "model", "effort", "cwd", "where") if said[k]})
            last["device"] = last["device"] or settled(said["computer"], devices)
            if said["account"]["label"]:
                last["account"] = said["account"]
        nodes.append(dict(last, id=r["id"], aliases=r["aliases"], boss=r["boss"], kind="session", name=r["name"] or last["name"], role=r["role"],
                          task=r["task"] or last["task"], note=r["note"], job=bool(r["job"]), pinned=bool(r["pinned"]), context=0, tmux="", pid=0, ended=r["ended"],
                          state=r["result"] or standing(r, now), **(dict(kept=True, heard=said["at"], told=said["limit"]) if said else {})))
    ids = {a: n["id"] for n in nodes for a in n["aliases"] + [n["id"]]}
    for n in nodes:
        n["boss"] = ids.get(n["boss"], "")
        if n["boss"] == n["id"]:
            n["boss"] = ""
    untangle(nodes)
    mine = here()
    for n in nodes:
        n["local"] = n["device"] == mine
        n["account"], n["limit"] = limits.of(n, devices)
        told = n.pop("told", None)
        if told and (not n["limit"] or n["limit"]["old"] and told["at"] > n["limit"]["at"]):
            n["limit"] = limits.told(told)
        del n["aliases"]
    order = {n["id"]: i for i, n in enumerate(sorted(nodes, key=lambda n: (n["started"], n["id"])))}
    nodes.sort(key=lambda n: order[n["id"]])
    for d in devices:
        d.pop("accounts", None)
        d.pop("host", None)
        words_from = [n["heard"] for n in nodes if n["device"] == d["id"] and n.get("kept") and not n["ended"] and n["state"] != "offline"]
        if words_from and not d["online"]:   # no app reports from there, but its agents do
            d.update(online=True, seen=max(words_from))
    return dict(now=now, here=mine, devices=devices, nodes=nodes, juice=limits.link())


def plain(name):
    return re.sub(r"[^a-z0-9]+", "", re.sub(r"\.(local|lan)$", "", (name or "").strip().lower()))


def settled(name, devices):
    """The id of the computer an agent says it runs on. One nobody has heard of joins the list."""
    wanted = plain(name)
    if not wanted:
        return ""
    found = next((d for d in devices if wanted in (plain(d["name"]), plain(d.get("host")))), None)
    if not found:
        found = dict(id=hashlib.sha256(wanted.encode()).hexdigest()[:8], name=words(name, 60), os="mac" if "mac" in wanted else "linux", online=False, seen=0,
                     glasses=[], accounts={}, host="")
        devices.append(found)
    return found["id"]


def known_computers():
    """Every computer this server knows, with the names it goes by."""
    with _lock:
        recall()
        return [device()] + [r["device"] for r in _remote.values()]


def untangle(nodes):
    """Links come from many places: never let them form a circle."""
    boss = {n["id"]: n["boss"] for n in nodes}
    for n in nodes:
        at, seen = n["id"], set()
        while at:
            if at in seen:
                n["boss"] = boss[n["id"]] = ""
                break
            seen.add(at)
            at = boss.get(at, "")


def whoami(rows):
    """The agent this command was started by, as a link others can use. '' when no agent did."""
    pid, known = os.getppid(), {r["pid"]: r for r in rows}
    for _ in range(40):
        if pid in known:
            ref = conversation.ref_of(known[pid])
            return ref.key if ref and ref.key else "pid:%d@%s" % (pid, here())
        try:
            pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout)
        except (ValueError, OSError, subprocess.SubprocessError):
            break
        if pid <= 1:
            break
    return ""


def outline(top=""):
    """The tree as text, for agents: all of it, or one agent and everyone below it."""
    found = tree()
    names = {d["id"]: d["name"] for d in found["devices"]}
    under, lines = {}, []
    for n in found["nodes"]:
        under.setdefault(n["boss"], []).append(n)

    def write(n, depth):
        about = [n["agent"], " ".join(w for w in (n["model"], n["effort"]) if w), names.get(n["device"], ""), n["account"].get("label", "")]
        left = "%d%% of its limit left%s" % (round(n["limit"]["left"]), ", an old reading" if n["limit"]["old"] else "") if n["limit"] else ""
        word = "no word for " + ago(found["now"] - n["heard"]) if n["state"] == "offline" and n.get("kept") else n["state"]
        lines.append("%s- %s [%s] (%s) id=%s%s" % ("  " * depth, n["name"] or n["agent"] or "agent", word,
                                                     ", ".join(w for w in about + [left] if w), n["id"], " · " + n["note"] if n["note"] else ""))
        for child in under.get(n["id"], ()):
            write(child, depth + 1)
    for n in [n for n in found["nodes"] if n["id"] == top] if top else under.get("", ()):
        write(n, 0)
    return "\n".join(lines) or "No agents are running."


def reset():
    """For tests."""
    global _local, _scanned, _recalled
    with _lock:
        _local, _scanned, _recalled = [], 0.0, False
        _remote.clear()
        _busy.clear()
        _seen.clear()
        _met.clear()

