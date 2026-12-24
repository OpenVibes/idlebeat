"""Demo server: the real dashboard with made-up sessions, for trying the UI and for screenshots.

    python3 server/manager.py demo [--port 8841]

Binds 127.0.0.1 only. Sign in with the key `demo`. Nothing here touches the real machine:
sessions are invented, and starting, stopping or compacting one only changes these lists in memory.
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

import agents
import events
import limits
from agents import custom
from api import ASSETS, VERSION, WEB

HOME = "/home/demo"
KEY = "demo"

_lock = threading.Lock()
_started = time.time()


def session(pid, agent, folder, where, age, rss, share, model="", effort="", used=0, tmux="", mode="interactive"):
    """One running session. `share` is how much of the time it is busy; sessions in tmux are Idlebeat's own."""
    return dict(pid=pid, provider=agent, cwd=HOME + "/" + folder, where=where, age=age, rss=rss << 20, share=share, model=model, effort=effort,
                used=used, tmux=tmux, managed=bool(tmux), sandboxed=bool(tmux), mode=mode, key="")


_sessions = [
    session(41207, "claude", "projects/orbit-api", "tmux", 3 * 3600 + 720, 412, .7, "opus", "high", 148000, "claude-7c21e0"),
    session(41388, "codex", "projects/orbit-api", "tmux", 2 * 3600 + 300, 236, .5, "gpt-6.2-sol", "medium", 233000, "codex-19be44"),
    session(52011, "claude", "projects/orbit-api", "VS Code", 47 * 60, 318, .25, "sonnet", "medium", 41000, mode="ide"),
    session(52990, "gemini", "projects/pixel-garden", "Terminal", 25 * 60, 198, .4, "gemini-4-hydrogen", "", 92000),
    session(53120, "agy", "projects/pixel-garden", "tmux", 18 * 60, 264, .15, "gemini-4-neon", "xhigh", 117000, "agy-5d0a91"),
    session(53377, "opencode", "projects/tide-tables", "tmux", 12 * 60, 301, .35, "opencode/big-pickle", "", 23000, "opencode-e81c07"),
    session(54002, "claude", "notes", "SSH", 95, 171, .9, "haiku", "", 9000, mode="headless"),
    session(54410, "aider", "dotfiles", "tmux", 9 * 3600 + 1200, 144, 0, "gpt-6.2-sol", "low", 0, "aider-04d2bb"),
]


# ---------------------------------------------------------------- agents and models

def model(ident, name, note="", efforts=(), window=0, usual=""):
    return dict(id=ident, name=name, note=note, efforts=list(efforts), default_effort=usual, window=window)


CLAUDE, CODEX = ("low", "medium", "high", "xhigh", "max"), ("low", "medium", "high", "xhigh")
MODELS = {
    "claude": ([model("opus", "Opus 5.5", "The most capable", CLAUDE, 1000000), model("sonnet", "Sonnet 5.5", "Quick and capable", CLAUDE, 1000000),
                model("haiku", "Haiku 5.5", "The quickest", CLAUDE, 200000)], CLAUDE, dict(model="opus", effort="high")),
    "codex": ([model("gpt-6.2-astra", "GPT-6.2-Astra", "For complex coding", CODEX, 258400, "medium"),
               model("gpt-6.2-sol", "GPT-6.2-Sol", "For everyday work", CODEX, 258400, "low")], CODEX, dict(model="gpt-6.2-astra", effort="high")),
    "gemini": ([model("gemini-4-carbon", "Gemini 4 Carbon", "The most capable", window=1048576),
                model("gemini-4-hydrogen", "Gemini 4 Hydrogen", "The quickest", window=1048576)], (), dict(model="gemini-4-carbon", effort="")),
    "agy": ([model("gemini-4-neon", "Gemini 4 Neon", "", CODEX, 1048576, "high"), model("gemini-4-hydrogen", "Gemini 4 Hydrogen", "", CODEX, 1048576, "medium")],
            CODEX, dict(model="gemini-4-neon", effort="high")),
    "opencode": ([model("opencode/big-pickle", "Big Pickle", "opencode, free", window=200000),
                  model("opencode/deepseek-v4.1-flash-free", "DeepSeek V4.1 Flash", "opencode, free", ("low", "high"), 200000)]
                 + [model("openrouter/" + i, n, "openrouter", window=w) for i, n, w in (
                     ("qwen3-coder", "Qwen3 Coder", 262144), ("glm-5", "GLM 5", 200000), ("kimi-k3", "Kimi K3", 262144), ("mistral-large", "Mistral Large", 128000))],
                 (), dict(model="opencode/big-pickle", effort="")),
}
AIDER = dict(id="aider", name="Aider", command="aider", model_args="--model {model}", effort_args="--reasoning-effort {effort}", prompt_args="",
             models=["gpt-6.2-sol", "sonnet"], efforts=["low", "medium", "high"], compact="", process="", color="#8fd3ff")
_custom = [custom.Custom(custom.clean(AIDER))]


def everyone():
    return [dict(a.describe(), installed=True) for a in agents.BUILTIN + tuple(_custom)]


def agent(ident):
    return next((a for a in everyone() if a["id"] == ident), None)


def catalog():
    out = []
    for a in everyone():
        found, efforts, usual = MODELS.get(a["id"], ([], (), dict(model="", effort="")))
        own = next((c for c in _custom if c.id == a["id"]), None)
        out.append(dict(a, models=own.models() if own else found, efforts=list(own.efforts if own else efforts), default=usual, asking=False))
    taken = [a["id"] for a in out]
    return dict(agents=out, presets=[p for p in custom.PRESETS if p["id"] not in taken], can_add=True, jailed=True,
                folders=list(dict.fromkeys(x["cwd"] for x in sorted(_past, key=lambda x: -x["updated"]))))


def look(x):
    """The model and context of a session, the way the server words them."""
    found = next((m for a in catalog()["agents"] if a["id"] == x["provider"] for m in a["models"] if m["id"] == x["model"]), None)
    window = found["window"] if found else 0
    return dict(model=x["model"], model_name=found["name"] if found else x["model"], effort=x["effort"],
                context=dict(used=x["used"], window=window, percent=min(100, round(x["used"] * 100 / window)) if window else 0))


# ---------------------------------------------------------------- what was said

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
    53377: dict(title="Tide chart for the harbour", session="o-demo", subagents=[], messages=[
        dict(role="user", text="Plot the next seven days of tides for the harbour as one SVG.", at=ago(11)),
        tool("read: data/harbour.csv", ago(10)), tool("write: charts/week.svg", ago(8)),
        dict(role="agent", text="`charts/week.svg` has all seven days, with high water labelled. The spring tide on Saturday reaches 4.6 m.", at=ago(7))]),
    54410: dict(title="", session="aider-04d2bb", subagents=[], partial=True, messages=[
        dict(role="user", text="Clean up my zsh aliases and remove the ones I never use.", at=ago(560)),
        dict(role="screen", text=""" Aider
 Model: gpt-6.2-sol with diff edit format
 Git repo: .git with 41 files

> Clean up my zsh aliases and remove the ones I never use.

 Removed 23 aliases that don't appear in your shell history.
 Applied edit to .zsh_aliases
 Commit 4e1d0a9 chore: drop unused aliases

> """, at=None)]),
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


# ---------------------------------------------------------------- earlier sessions

def earlier(hours, agent_, folder, title, prompt, model_, effort="", used=0, one_shot=False, reply=""):
    key = agent_ + ":" + secrets.token_hex(6)
    return dict(key=key, provider=agent_, session=key.split(":")[1], cwd=HOME + "/" + folder, title=title, prompt=prompt, created=T0 - hours * 3600 - 1500,
                updated=T0 - hours * 3600, size=60000, one_shot=one_shot, model=model_, effort=effort, used=used, reply=reply)


_past = [
    earlier(1.2, "claude", "projects/orbit-api", "Add OpenAPI docs", "Document every /v1 endpoint with OpenAPI and serve it at /docs", "opus", "high", 214000,
            reply="All 14 endpoints are documented and `/docs` serves them. The examples come from the test fixtures, so they can't drift."),
    earlier(3.5, "opencode", "projects/tide-tables", "Parse the harbour PDF", "Turn the harbour office's tide PDF into a CSV", "opencode/big-pickle", "", 58000),
    earlier(5, "codex", "projects/orbit-api", "Fix flaky websocket test", "test_reconnect fails one time in ten on CI, find out why", "gpt-6.2-astra", "high", 171000,
            reply="It was a race: the client reconnected before the server had closed the old socket. The test waits for the close frame now; 500 runs passed."),
    earlier(7, "claude", "notes", "Weekly summary", "Summarise this week's notes", "haiku", "", 12000, one_shot=True),
    earlier(22, "agy", "projects/pixel-garden", "Level-up animation", "Design three level-up animations and let me pick one", "gemini-4-neon", "high", 96000),
    earlier(25, "claude", "projects/pixel-garden", "Save games in IndexedDB", "Move save games from localStorage to IndexedDB without losing anyone's garden", "sonnet", "medium", 388000),
    earlier(28, "aider", "dotfiles", "Port prompt to starship", "Port my zsh prompt to starship", "sonnet"),
    earlier(31, "gemini", "projects/pixel-garden", "Pixel art palette", "Suggest a 16-colour palette for autumn", "gemini-4-carbon", "", 21000),
    earlier(52, "codex", "projects/tide-tables", "Moon phase maths", "Work out the moon phase for any date without a library", "gpt-6.2-sol", "medium", 64000),
    earlier(55, "claude", "projects/orbit-api", "Audit the auth middleware", "Find every place that reads the API key header", "opus", "xhigh", 720000),
    earlier(76, "claude", "projects/orbit-api", "Postgres migration plan", "Plan the move from SQLite to Postgres with no downtime", "opus", "max", 455000),
    earlier(101, "opencode", "notes", "Recipe index", "Make an index page for my recipes", "openrouter/qwen3-coder", "", 33000),
    earlier(126, "codex", "dotfiles", "Faster shell startup", "zsh takes 900 ms to start, make it faster", "gpt-6.2-sol", "low", 48000),
    earlier(240, "claude", "projects/pixel-garden", "First playable garden", "Build a tiny garden game in one HTML file", "sonnet", "high", 162000),
    earlier(310, "agy", "projects/tide-tables", "Harbour map", "Draw the harbour as an SVG map", "gemini-4-hydrogen", "medium", 41000),
    earlier(500, "claude", "notes", "Reading list", "Sort my reading list by how long each book is", "haiku", "", 15000),
]


def past_item(x):
    a = agent(x["provider"]) or dict(resume=False, fork=False)
    return dict({k: v for k, v in x.items() if k not in ("reply", "used", "messages")}, **dict(look(x), pid=0, resume=a["resume"], fork=a["fork"], why=""))


def history(q):
    words = q.get("q", "").lower().split()
    found, counts, hidden = [], {}, 0
    for x in sorted(_past, key=lambda x: -x["updated"]):
        if not all(w in " ".join((x["title"], x["prompt"], x["cwd"], x["model"], x["provider"])).lower() for w in words):
            continue
        mine = q.get("agent", "") in ("", x["provider"])
        if x["one_shot"] and q.get("one_shot") != "1":
            hidden += mine
            continue
        counts[x["provider"]] = counts.get(x["provider"], 0) + 1
        if mine:
            found.append(past_item(x))
    offset, limit = int(q.get("offset", 0)), int(q.get("limit", 40))
    return dict(items=found[offset:offset + limit], total=len(found), counts=counts, hidden=hidden, more=offset + limit < len(found))


def into_the_past(x):
    """A session that was stopped: it can still be read and reopened."""
    talk = _talk.get(x["pid"])
    if talk and talk.get("session"):
        _past.append(dict(key=x["provider"] + ":" + talk["session"], provider=x["provider"], session=talk["session"], cwd=x["cwd"], title=talk.get("title", ""),
                          prompt=last_prompt(x["pid"]), created=_started - x["age"], updated=time.time(), size=60000, one_shot=False, model=x["model"],
                          effort=x["effort"], used=x["used"], reply="", messages=talk["messages"]))


def past_conversation(key):
    x = next((x for x in _past if x["key"] == key), None)
    if not x:
        return None
    at = x["updated"]
    msgs = [dict(role="user", text=x["prompt"], at=at - 1400), dict(role="agent", text="I'll read the code first, then come back with a plan.", at=at - 1380),
            tool("Read: README.md", at - 1300), tool("Grep: TODO", at - 1290), tool("Edit: 3 files", at - 700), tool("Bash: make test", at - 300),
            dict(role="agent", text=x["reply"] or "Done. The tests pass, and the changes are in three files.", at=at)]
    msgs = x.get("messages") or msgs
    a = agent(x["provider"])
    return dict(look(x), provider=x["provider"], name=a["name"], key=key, session=x["session"], status="", title=x["title"], cwd=x["cwd"], messages=msgs, subagents=[],
                limit="", partial=False, source="demo", can_fork=a["fork"], total=len(msgs), pid=0)


# ---------------------------------------------------------------- what runs now

def last_prompt(pid):
    users = [m for m in _talk.get(pid, {}).get("messages", []) if m["role"] == "user"]
    return users[-1]["text"] if users else ""


def by_pid(pid):
    return next((x for x in _sessions if x["pid"] == pid), None)


def snapshot(role):
    now = time.time()
    rows = []
    with _lock:
        about = {a["id"]: a for a in everyone()}
        for x in _sessions:
            # A session is busy in stretches: flip a slow coin per 20-second window.
            busy = random.Random(x["pid"] * 7919 + int((now - _started) / 20)).random() < x["share"]
            cpu = random.uniform(9, 46) if busy else random.uniform(0, 1.5)
            talk = _talk.get(x["pid"], {})
            row = dict({k: v for k, v in x.items() if k not in ("share", "used")}, **look(x))
            row.update(parent=1, age=int(x["age"] + now - _started), terminal=f"/dev/pts/{x['pid'] % 9}" if x["where"] in ("tmux", "Terminal", "SSH") else "",
                       cpu=round(cpu, 1), active=cpu >= 5, prompt=last_prompt(x["pid"]), title=talk.get("title", ""), session=talk.get("session", ""),
                       subagents=sum(1 for s in talk.get("subagents", []) if s["status"] == "running"),
                       can_switch=x["managed"] and about[x["provider"]]["switch"], can_compact=bool(x["tmux"]) and about[x["provider"]]["compact"])
            if x["provider"] == "claude":
                row["status"] = "waiting" if x["pid"] == 52011 else "busy" if busy else "idle"
            rows.append(row)
        unseen = [i for i in _inbox if not i["seen"]]
        jobs = [dict(j) for j in _jobs if j["status"] == "running"]
    rows.sort(key=lambda r: r["age"])
    return dict(host="demo-server", account="demo", role=role, os="linux", home=HOME, version=VERSION, tools=list(about), agents=list(about.values()),
                sessions=rows, jobs=jobs, inbox=dict(unseen=len(unseen), newest=dict(unseen[0], url=link(unseen[0])) if unseen else None))


def link(item):
    return "/dl/file/%s/%d/demo/%s" % (item["id"], int(time.time()) + 900, urllib.parse.quote(item["name"]))


def conversation(pid, subagent=""):
    t, x = _talk.get(pid) or dict(messages=[], subagents=[]), by_pid(pid)
    if not x:
        return None
    a = agent(x["provider"])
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
    return dict(look(x), provider=a["id"], name=a["name"], key=a["id"] + ":" + t.get("session", ""), session=t.get("session", ""), status="", title=t.get("title", ""),
                cwd=x["cwd"], messages=msgs, subagents=t.get("subagents", []), limit=t.get("limit", "") if not subagent else "",
                partial=t.get("partial", False), source="demo", can_fork=a["fork"], total=len(msgs), pid=pid)


# ---------------------------------------------------------------- doing things

def begin(provider, cwd, first, model_="", effort="", used=0, title="", messages=()):
    pid = 60000 + len(_sessions) + secrets.randbelow(90) * 100
    name = provider + "-" + secrets.token_hex(3)
    usual = MODELS.get(provider, ((), (), dict(model="", effort="")))[2]
    _sessions.append(dict(session(pid, provider, "", "tmux", -(time.time() - _started), 150, .6, model_ or usual["model"], effort or usual["effort"], used, name), cwd=cwd))
    _talk[pid] = dict(title=title, session=secrets.token_hex(6), subagents=[],
                      messages=list(messages) + ([dict(role="user", text=first, at=time.time())] if first else []))
    if first:
        reply_later(pid)
    return name


def source(data):
    """(conversation, cwd) a request is about."""
    c = past_conversation(data["key"]) if data.get("key") else conversation(data.get("pid"))
    return c, c["cwd"] if c else ""


_jobs = []


def compact(data):
    convo, cwd = source(data)
    into = data.get("into") or {}
    reader = into.get("provider") or data.get("provider")
    job = dict(id=secrets.token_hex(6), kind="compact", status="running", stage="Reading the conversation", provider=convo["provider"], writer=data.get("provider"),
               into=reader, title=convo["title"], cwd=cwd, key=convo["key"], pid=convo["pid"], before=convo["context"]["used"], name="", file="", error="",
               started=time.time(), ended=0)
    _jobs.insert(0, job)

    def run():
        for seconds, stage in ((2, agent(job["writer"])["name"] + " is writing the summary"), (6, "Starting " + agent(reader)["name"])):
            time.sleep(seconds)
            job["stage"] = stage
        time.sleep(1.5)
        with _lock:
            brief = "Where things stand: the limiter works and is tested; the docs and the write path to Postgres are left. Ready when you are."
            name = begin(reader, cwd, "", into.get("model") or "", into.get("effort") or "", 4200, convo["title"],
                         [dict(role="user", text="Read .idlebeat/brief-demo.md and carry on.", at=time.time()), dict(role="agent", text=brief, at=time.time())])
            if data.get("stop"):
                _sessions[:] = [x for x in _sessions if x["pid"] != job["pid"]]
            job.update(status="done", stage="Done", name=name, ended=time.time())
    threading.Thread(target=run, daemon=True).start()
    return dict(job)


def markdown(c):
    lines = ["# " + (c["title"] or "Session") + " · " + c["name"], ""]
    for m in c["messages"]:
        lines += ["## User" if m["role"] == "user" else "### " + c["name"] if m["role"] == "agent" else "-", "", m["text"], ""]
    return "\n".join(lines)


def reply_later(pid):
    def run():
        time.sleep(2.5)
        with _lock:
            talk = _talk.setdefault(pid, dict(messages=[], subagents=[]))
            talk["messages"].append(tool("Read: README.md", time.time()))
            talk["messages"].append(dict(role="agent", text="On it. (This is the demo server: replies are made up.)", at=time.time()))
            row = by_pid(pid)
            if row:
                row["used"] += 2600
        if row:
            events.emit("finished", pid=pid, provider=row["provider"], cwd=row["cwd"], tmux=row["tmux"],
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
                ident = urllib.parse.unquote(parts[3])
                convo = conversation(int(ident)) if ident.isdigit() else past_conversation(ident)
                if not convo:
                    return self.reply(404, "That session has ended")
                return self.reply(200, markdown(convo).encode(), "text/markdown",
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
        if path == "/api/agents":
            return self.reply(200, catalog())
        if path == "/api/history":
            return self.reply(200, history(q))
        if path == "/api/jobs":
            return self.reply(200, dict(jobs=_jobs))
        if path == "/api/crew":
            with _lock:
                return self.reply(200, hierarchy())
        pid = int(q.get("pid", "0") or 0)
        if path == "/api/conversation":
            with _lock:
                c = past_conversation(q["key"]) if q.get("key") else conversation(pid, q.get("subagent", ""))
            return self.reply(200, c) if c else self.reply(404, "That session is gone")
        if path == "/api/screen":
            return self.reply(200, dict(text=SCREEN))
        if path == "/api/export":
            return self.reply(200, dict(url="/dl/export/%s/0/demo/conversation.md" % urllib.parse.quote(q.get("key") or str(pid), safe="")))
        self.reply(404, "Unknown endpoint")

    def do_POST(self):
        if not self.authed():
            return self.reply(401, "Use the key: demo")
        try:
            data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", "0")), 256 << 10)))
        except ValueError:
            return self.reply(400, "Invalid request")
        with _lock:
            options = data.get("model") or "", data.get("effort") or ""
            if self.path == "/api/start" and agent(data.get("provider")):
                cwd = str(data.get("cwd") or "~/Desktop").replace("~", HOME, 1)
                return self.reply(200, dict(ok=True, name=begin(data["provider"], cwd, data.get("prompt") or "", *options), cwd=cwd))
            if self.path in ("/api/handoff", "/api/compact") and not data.get("here"):
                convo, cwd = source(data)
                if not convo or not agent(data.get("provider")):
                    return self.reply(404, "That session has ended")
                if self.path == "/api/compact":
                    return self.reply(200, dict(ok=True, job=compact(data)))
                if data.get("mode") in ("resume", "fork"):
                    name = begin(data["provider"], cwd, data.get("note") or "", *options, convo["context"]["used"], convo["title"], convo["messages"])
                else:
                    name = begin(data["provider"], cwd, "Read .idlebeat/handoff-demo.md and carry on with the user's last request.", *options, 9000, convo["title"])
                return self.reply(200, dict(ok=True, name=name, cwd=cwd))
            if self.path.startswith("/api/crew/"):
                return self.reply(200, crew_change(self.path.rsplit("/", 1)[1], data))
            row = by_pid(data.get("pid"))
            if self.path in ("/api/compact", "/api/switch"):
                if not row:
                    return self.reply(404, "That session has ended")
                if self.path == "/api/compact":
                    row["used"] = int(row["used"] * .12)
                    _talk[row["pid"]]["messages"].append(dict(role="note", kind="compact", text="Context compacted", at=time.time()))
                else:
                    row.update({k: data[k] for k in ("model", "effort") if k in data})
                return self.reply(200, dict(ok=True, name=row["tmux"]))
            if self.path in ("/api/agents/save", "/api/agents/delete", "/api/agents/refresh"):
                if self.path.endswith("refresh"):
                    return self.reply(200, catalog())
                gone = data.get("editing") or data.get("id")
                if self.path.endswith("delete"):
                    if any(x["provider"] == gone for x in _sessions):
                        return self.reply(409, "%s is running. Stop its sessions first: without it here, Idlebeat couldn't show them" % agent(gone)["name"])
                    _custom[:] = [c for c in _custom if c.id != gone]
                    return self.reply(200, dict(ok=True))
                try:
                    spec = data.get("agent") or {}
                    new = custom.Custom(custom.clean(dict(spec, id=gone) if gone else spec, [a["id"] for a in everyone() if a["id"] != gone]))
                except ValueError as e:
                    return self.reply(400, str(e))
                _custom[:] = [c for c in _custom if c.id != new.id] + [new]
                return self.reply(200, dict(ok=True, agent=dict(new.describe(), installed=True)))
            if self.path == "/api/stop":
                x = next((x for x in _sessions if x["managed"] and x["tmux"] == data.get("name")), None)
                if not x:
                    return self.reply(404, "Unknown managed session")
                _sessions.remove(x)
                into_the_past(x)
                return self.reply(200, {"ok": True})
            if self.path == "/api/send" and isinstance(data.get("text"), str):
                pid = data.get("pid")
                _talk.setdefault(pid, dict(messages=[], subagents=[]))["messages"].append(dict(role="user", text=data["text"], at=time.time()))
                reply_later(pid)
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


# ---------------------------------------------------------------- the hierarchy

LAPTOP, SERVER = "aaaa0001", "aaaa0002"
YOU, STUDIO = dict(id="acc-maya", label="maya@example.com", plan="Max"), dict(id="", label="studio@example.com", plan="Plus")


def pot(agent_, account, plan, *windows):
    return dict(agent=agent_, account=account, plan=plan, at=time.time() - 40, source="juice", error="",
                windows=[dict(title=t, minutes=m, left=left, resets_at=time.time() + 60 * back) for t, m, left, back in windows])


def pots():
    return {LAPTOP: [pot("claude", "maya@example.com", "Max", ("5 hours", 300, 64, 131), ("Week", 10080, 71, 4000)),
                     pot("codex", "studio@example.com", "Plus", ("Week", 10080, 88, 7000))],
            SERVER: [pot("claude", "maya@example.com", "Max", ("5 hours", 300, 64, 131), ("Week", 10080, 71, 4000)),
                     pot("codex", "studio@example.com", "Plus", ("5 hours", 300, 0, 42), ("Week", 10080, 34, 7000)),
                     pot("agy", "maya@example.com", "Pro", ("Week", 10080, 17, 2900))]}


def member(ident, boss, agent_, name, state, model_, effort, device, where, minutes, **more):
    who = STUDIO if agent_ == "codex" else dict(YOU, plan="Pro") if agent_ == "agy" else YOU
    return dict(dict(id=ident, boss=boss, kind="session", agent=agent_, name=name, role="", task="", note="", model=model_, effort=effort, state=state, context=0,
                     cwd=HOME + "/projects/orbit-api", where=where, tmux="", pid=0, mode="interactive", sandboxed=device == SERVER, started=T0 - minutes * 60, ended=0,
                     account=who, device=device, job=False, pinned=False), **more)


_crew = [
    member("m", "", "claude", "Ship Orbit 2.0", "working", "Opus 5.6", "high", LAPTOP, "Claude", 96, kept=True, heard=40, task="Plan the release, hand out the work, check what comes back"),
    member("api", "m", "claude", "Rate limiting", "working", "Opus", "high", SERVER, "tmux", 72, tmux="claude-7c21e0", pid=41207, task="60 requests a minute per key, with tests"),
    member("api/a91f02c", "api", "claude", "Write integration tests for the limiter", "working", "Sonnet 5.5", "", SERVER, "", 6, kind="subagent", pid=41207, sub="a91f02c"),
    member("api/b17e9d0", "api", "claude", "Audit the auth middleware", "done", "Haiku 5.5", "", SERVER, "", 14, kind="subagent", pid=41207, sub="b17e9d0", ended=T0 - 660),
    member("db", "m", "codex", "Move the store to Postgres", "idle", "GPT-6.2-Sol", "medium", SERVER, "tmux", 70, tmux="codex-19be44", pid=41388, task="Keep the old file as a fallback for one release"),
    member("web", "m", "claude", "Web app", "working", "Opus 5.6", "medium", LAPTOP, "Claude", 55, kept=True, heard=150, task="The orbit list, the map and the settings page"),
    member("web1", "web", "agy", "Orbit map", "working", "Gemini 4 Neon", "xhigh", SERVER, "tmux", 31, mode="headless", job=True, note="Panning works; labels next"),
    member("web2", "web", "agy", "Settings page", "down", "Gemini 4 Neon", "high", SERVER, "tmux", 28, mode="headless", job=True, ended=T0 - 300),
    member("web3", "web", "claude", "Accessibility review", "waiting", "Sonnet 5.6", "medium", LAPTOP, "Terminal", 12, task="May it install axe-core?"),
    member("docs", "m", "codex", "API docs", "done", "GPT-6.2-Astra", "high", LAPTOP, "Terminal", 64, mode="headless", job=True, ended=T0 - 1500, note="14 endpoints, examples from the fixtures"),
    member("tide", "", "opencode", "Tide chart for the harbour", "idle", "Big Pickle", "", SERVER, "tmux", 12, tmux="opencode-e81c07", pid=53377, cwd=HOME + "/projects/tide-tables", account=dict(id="", label="", plan="")),
    member("own", "", "claude", "Tidy the reading list", "idle", "Haiku 5.5", "", LAPTOP, "Claude", 200, account=dict(id="7f3e21", label="", plan=""), cwd=HOME + "/notes"),
]
_juice_on = [True]


def hierarchy():
    now, shelf = time.time(), pots()
    devices = [dict(id=SERVER, name="Tower", os="linux", online=True, seen=now, glasses=shelf[SERVER]), dict(id=LAPTOP, name="Laptop", os="mac", online=True, seen=now, glasses=shelf[LAPTOP])]
    for d in devices:
        d["glasses"] = [dict(g, **limits.reading(g)) for g in d["glasses"]]
    nodes = []
    for n in _crew:
        account, limit = limits.of(n, [dict(d, accounts={}) for d in devices])
        nodes.append(dict(n, account=account, limit=limit, local=n["device"] == SERVER, **(dict(heard=now - n["heard"]) if n.get("kept") else {})))
    return dict(now=now, here=SERVER, devices=devices, nodes=nodes, juice=dict(connected=_juice_on[0], url="http://100.64.0.1:8980" if _juice_on[0] else "", error=""), sharing=[])


def crew_change(path, data):
    n = next((n for n in _crew if n["id"] == data.get("ref")), None)
    if path == "forget":
        gone = {x["id"] for x in _crew if x is n or (data.get("finished") and x["ended"] and x["kind"] == "session")}
        _crew[:] = [x for x in _crew if x["id"] not in gone and x["boss"] not in gone]
    elif path == "move" and n:
        n["boss"] = data.get("boss") or ""
    elif path == "account":
        for x in _crew:
            if x["account"]["id"] == data.get("id"):
                x["account"] = dict(x["account"], label=str(data.get("label"))[:120])
    elif path == "juice":
        _juice_on[0] = bool(data.get("url"))
        return dict(ok=True, computers=["Tower", "Laptop"])
    return dict(ok=True)


# What the demo's event feed says, one item every EVENT_EVERY seconds, round and round.
# IDLEBEAT_DEMO_EVENTS=<seconds> changes the pace; 0 turns the script off (clean screenshots).
EVENT_EVERY = float(os.environ.get("IDLEBEAT_DEMO_EVENTS", "20"))
SCRIPT = [
    ("finished", 41207, dict(title="rate-limit-orbits", worked=412,
                             text="Done: the limiter has integration tests now. **18 pass**, and `/healthz` is exempt.")),
    ("waiting", 52011, dict(state="waiting", text="I need to run `npm run build` to check the bundle size. Allow it?")),
    ("down", 0, dict(provider="agy", cwd=HOME + "/projects/orbit-api", tmux="", title="Settings page", text="It stopped without saying it was done.")),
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
        row = by_pid(pid)
        if pid and not row:
            step += 1
            continue
        where = dict(pid=pid, provider=row["provider"], cwd=row["cwd"], tmux=row["tmux"]) if row else {}
        events.emit(kind, **where, **extra)
        step += 1


def serve(port):
    print(f"Idlebeat demo on http://127.0.0.1:{port}/  (key: {KEY})", flush=True)
    if EVENT_EVERY > 0:
        threading.Thread(target=narrate, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
