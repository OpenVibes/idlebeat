"""The hierarchy in the hands of the agents: MCP tools a manager uses to put its team in the tree and keep it true.

Nothing has to run on the agents' computers for this. What an agent says is kept on the server (crew.py, a record's `said`) and
counts for as long as it said it would; an agent that is also seen running is shown as it is seen. These tools only change what the
tree shows: they never start or stop an agent.
"""
import hashlib
import re
import secrets
import time

import agents
import crew
from launch import Refused

MOST = 60              # agents in one call
STATES = ("starting", "working", "waiting", "idle", "done", "failed", "down")
OVER = ("done", "failed", "down")
CLIS = {"claude code": "claude", "claude-code": "claude", "codex cli": "codex", "antigravity": "agy", "gemini cli": "gemini"}

SESSION = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}   # where a CLI tells its own agents who they are
UUID = r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"

GUIDE = ("The user watches their agents as a tree in Idlebeat, and you keep your part of it, from any computer. When you are about to hand work to other agents "
         "(subagents, other CLIs, other sessions), first call build_hierarchy with yourself as the manager and everyone you will start. Then keep it true: "
         "update_agents when one starts, gets on, gets stuck or fails, check_in before a long wait, agent_done when one is finished, and for yourself at the end. "
         "While your team works you are working too, even when you only wait for them. Ending a turn otherwise: waiting when you need the user, idle when nobody is busy.")


# ---------------------------------------------------------------- what the tools take

def _s(text, **more):
    return dict(type="string", description=text, **more)


def _fields():
    names = ", ".join(d["name"] + (" (%s)" % d["host"] if d.get("host") and crew.plain(d["host"]) != crew.plain(d["name"]) else "") for d in crew.known_computers())
    return dict(
        name=_s("A short name, for example Web app lead"),
        role=_s("For example Manager, Lead, Builder, Reviewer"),
        task=_s("What it works on, one sentence"),
        progress=_s("How it is going, one line. Replaces the last one"),
        state=_s("waiting = it needs the user", enum=list(STATES)),
        agent=_s("The CLI it runs in: claude, codex, agy, gemini, opencode or another name"),
        model=_s("Its model, for example claude-opus-5-6"),
        effort=_s("Its reasoning effort"),
        computer=_s("The computer it runs on: a name from this list, or a new one. Known: " + names),
        app=_s("Where it runs there, for example Claude app, Terminal, tmux"),
        folder=_s("Its working folder"),
        account=_s("The account it is signed in with, if you know it"),
        plan=_s("That account's plan"),
        limit=dict(type="object", description="What is left of that account's usage limit, if you know it. Never guess it", required=["left"], properties=dict(
            left=dict(type="number", description="Percent left, 0 to 100"), window=_s("For example 5 hours or Week"),
            resets_in=dict(type="number", description="Minutes until it resets"))),
        subagent=dict(type="boolean", description="It is a subagent inside its boss's own session. Name it exactly like the description you start it with"),
        runs_as=_s("Where it really runs, once you know: tmux:<name>, pid:<number>, claude:<session id> or codex:<thread id>. If Idlebeat can see it there, it watches it for you"),
        next_word_in=dict(type="number", description="Minutes until you will say something about it again (default %d). After that it shows as not heard from, and much later as down" % crew.WORD))


def tools():
    fields = _fields()
    you = {k: {w: v for w, v in f.items() if w != "description"} for k, f in fields.items() if k not in ("subagent", "runs_as")}   # said once is enough
    you.update({k: fields[k] for k in ("computer", "runs_as", "next_word_in")})
    you["name"] = _s("What this job is, in the user's words, for example Ship Orbit 2.0. Not just Manager")
    boss = _s("Who it works for: an id from this call or an earlier one. Default: the manager")
    key = _s("A short id of your own, like web-lead, or the real one: claude:<session id>, codex:<thread id>, tmux:<name>")
    return [
        dict(name="build_hierarchy", description=(
            "Show the user your team as a tree, before or while you hand out work: you at the top, the agents you start below you, theirs below them. It is kept on "
            "the server, so it works from any computer and no app has to be open there. Call it again to add people; the same ids are updated, nobody is removed. "
            "The answer has everyone's id. Tell your leads theirs, so they can build their own team below it."),
             inputSchema=dict(type="object", required=["manager"], properties=dict(
                 manager=dict(type="object", required=["id", "name", "computer", "agent"], description="You", properties=dict(
                     you, id=_s("Who you are, so nobody else takes your place and Idlebeat knows you when it sees you. Claude Code: run echo $CLAUDE_CODE_SESSION_ID "
                                "in your shell first and give claude:<its output>. Codex: echo $CODEX_THREAD_ID, and codex:<its output>. Never make these up. "
                                "Any other CLI: an id of your own that nobody else would use. "
                                "If somebody put you in the tree already, the id they gave you, with yours in runs_as"),
                     reports_to=_s("Your own boss's id, if you have one"))),
                 agents=dict(type="array", maxItems=MOST, description="Everyone below you, at any depth", items=dict(
                     type="object", required=["name", "agent"], properties=dict(fields, id=key, reports_to=boss)))))),
        dict(name="update_agents", description=(
            "Keep the tree true: say what changed for one or more agents, yourself included. Anything you leave out stays as it is. It also counts as a sign of life."),
             inputSchema=dict(type="object", required=["agents"], properties=dict(
                 manager=_s("Your own id, needed when you use the short ids of your team"),
                 agents=dict(type="array", minItems=1, maxItems=MOST, items=dict(type="object", required=["id"], properties=dict(
                     fields, id=_s("Its id"), reports_to=_s("Move it below this agent. Empty: below nobody"))))))),
        dict(name="check_in", description=(
            "Say that you are still at it. Do it before a long wait and every now and then during long work: an agent nobody hears from is shown as not heard from, "
            "and later as down."),
             inputSchema=dict(type="object", required=["agent"], properties=dict(
                 agent=_s("Your id"), progress=fields["progress"], state=_s("If it changed", enum=["working", "waiting", "idle"]),
                 team=dict(type="boolean", description="You have looked, and everyone below you who isn't finished still runs too"),
                 next_word_in=fields["next_word_in"]))),
        dict(name="agent_done", description="Say that an agent of the hierarchy, or you yourself, has finished its work, or failed.",
             inputSchema=dict(type="object", required=["agent"], properties=dict(
                 agent=_s("Its id, or tmux:<session name>"), ok=dict(type="boolean", description="false when it failed"), note=_s("One line on the result"),
                 manager=_s("Your own id, needed when you use a short id"),
                 team=dict(type="boolean", description="Everyone below it is finished too")))),
        dict(name="remove_agents", description=(
            "Take agents out of the tree: ones you put there by mistake, or those who are finished. It doesn't stop anybody. Who worked for them moves up to their boss."),
             inputSchema=dict(type="object", properties=dict(
                 manager=_s("Your own id"), agents=dict(type="array", maxItems=MOST, items=_s("An id")),
                 finished=dict(type="boolean", description="Everyone below the manager who is finished")))),
        dict(name="list_agents", description=(
            "The agents running on the user's computers as a tree: who started whom, what each is doing, on which computer and account, and how "
            "much of its usage limit is left. Each line ends with the agent's id."),
             inputSchema=dict(type="object", properties=dict(below=_s("Only this agent and its team")))),
        dict(name="link_agent", description=(
            "Put one agent that runs on this server below another one. For a whole team, or agents on other computers, use build_hierarchy. "
            "Agents you start as your own child processes, and your subagents, are linked by themselves where Idlebeat sees them."),
             inputSchema=dict(type="object", required=["agent", "boss"], properties=dict(
                 agent=_s("tmux:<session name>, pid:<number>, claude:<session id>, or an id from list_agents"), boss=_s("Who it works for, in the same form: usually you"),
                 name=fields["name"], role=fields["role"], task=fields["task"]))),
    ]


# ---------------------------------------------------------------- names

def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48]


def own(key, of):
    """The id of an agent that has none of its own: the same words under the same manager give the same one, so building twice changes nothing."""
    if not slug(key):
        raise Refused(400, "Give every agent a name, or an id with letters or numbers")
    return "kept:%s.%s" % (hashlib.sha256(of.encode()).hexdigest()[:6], slug(key))


def place(name):
    """The id of a computer Idlebeat knows, by its name."""
    wanted = crew.plain(name)
    return next((d["id"] for d in crew.known_computers() if wanted and wanted in (crew.plain(d["name"]), crew.plain(d.get("host")))), "")


def find(found, ref, manager=""):
    """The record an agent means, by any id or by its short one."""
    ref = _text(dict(ref=ref), "ref")
    if not ref:
        raise Refused(400, "Say which agent this is about")
    if ":" in ref:
        full = crew.full(ref)
        r = crew._of(found, full)
        if not r and any(full in n["aliases"] for n in crew.everything() if n["kind"] == "session"):
            r = crew.blank(full, time.time())   # it runs, but nobody has written anything about it yet
            found.append(r)
    else:
        top = crew._of(found, crew.full(manager)) if ":" in (manager or "") else None
        r = crew._of(found, own(ref, top["id"])) if top else None
        if not r:
            close = [x for x in found if x["id"].startswith("kept:") and x["id"].split(".", 1)[-1] == slug(ref)]
            if len(close) > 1:
                raise Refused(409, "More than one agent is called %s: %s. Use the whole id" % (ref, ", ".join(x["id"] for x in close[:6])))
            r = close[0] if close else None
    if not r:
        raise Refused(404, "No agent %s in the hierarchy. list_agents shows who is there; build_hierarchy adds them" % ref[:80])
    return r


# ---------------------------------------------------------------- checking what comes in

def _text(item, key, most=200):
    value = item.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise Refused(400, "%s must be text" % key)
    return crew.words(value, most)


def _number(item, key, low, high):
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value != value:
        raise Refused(400, "%s must be a number" % key)
    return max(low, min(high, value))


def _items(args, key):
    value = args.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MOST or not all(isinstance(i, dict) for i in value):
        raise Refused(400, "%s must be a list of at most %d agents" % (key, MOST))
    return value


def _limit(item, now, before):
    limit = item.get("limit")
    if limit is None:
        return before
    if not isinstance(limit, dict) or _number(limit, "left", 0, 100) is None:
        raise Refused(400, "limit needs left, in percent")
    reset = _number(limit, "resets_in", 0, 60 * 24 * 40)
    return dict(left=_number(limit, "left", 0, 100), window=_text(limit, "window", 40), resets_at=now + reset * 60 if reset else 0, at=now)


def tell(r, item, now, state="working", computer=""):
    """Write down what somebody says about an agent. `state` and `computer`: what counts when it is new and nothing is said."""
    asked = _text(item, "state")
    if asked and asked not in STATES:
        raise Refused(400, "state is one of " + ", ".join(STATES))
    before = r["said"] or dict(agent="", model="", effort="", state="", cwd="", where="", computer=computer, account=dict(id="", label="", plan=""), limit=None,
                               inside=False, every=crew.WORD)
    said = dict(before, at=now, limit=_limit(item, now, before["limit"]))
    cli = _text(item, "agent", 40).lower()
    for key, value in (("agent", CLIS.get(cli, cli)), ("model", _text(item, "model", 80)), ("effort", _text(item, "effort", 20)), ("cwd", _text(item, "folder", 300)),
                       ("where", _text(item, "app", 60)), ("computer", _text(item, "computer", 60))):
        said[key] = value or before[key]
    adapter = agents.get(said["agent"]) if said["agent"] else None
    if adapter and said["model"]:
        said["model"] = adapter.model_name(said["model"]) or said["model"]
    said["account"] = dict(id="", label=_text(item, "account", 120) or before["account"]["label"], plan=_text(item, "plan", 40) or before["account"]["plan"])
    said["every"] = _number(item, "next_word_in", 1, 24 * 60) or before["every"]
    if isinstance(item.get("subagent"), bool):
        said["inside"] = item["subagent"]
    r.update({k: _text(item, given, most) or r[k] for k, given, most in (("name", "name", 120), ("role", "role", 40), ("task", "task", 400), ("note", "progress", 400))})
    if asked in OVER:
        r.update(ended=now, result=asked)
    elif asked or r["result"] in ("down", "ended"):   # it speaks, so it isn't gone
        r.update(ended=0, result="")
    if asked not in OVER:
        said["state"] = asked or before["state"] or state
    r["said"] = said


def settle(found, r, ref):
    """This agent turned out to run as `ref`: from now on both names mean it. Gives back the record this one replaces, if there was one."""
    ref = crew.full(ref, place(r["said"]["computer"]))
    other = crew._of(found, ref)
    if other is r:
        return []
    if other:
        if crew._of([r], other["boss"]) or crew._of([other], r["boss"]):
            raise Refused(409, "%s is another agent of this tree" % ref)
        r.update(last=other["last"], job=other["job"], created=min(r["created"], other["created"]), aliases=list(dict.fromkeys(r["aliases"] + other["aliases"]))[-12:])
        if other["ended"] and not r["ended"]:
            r.update(ended=other["ended"], result=other["result"], note=r["note"] or other["note"])
        found.remove(other)
        return [other["id"]]
    r["aliases"] = (r["aliases"] + [ref])[-12:]
    return []


def put(found, r, boss):
    """Below whom. The user's own choice in the app stays."""
    if r["pinned"]:
        return
    r["boss"] = boss
    if crew.loops(found, r):
        raise Refused(409, "That would put %s below itself" % (r["name"] or r["id"]))


# ---------------------------------------------------------------- the tools

def build(args):
    me, team, now = args.get("manager"), _items(args, "agents"), time.time()
    if not isinstance(me, dict) or not _text(me, "name"):
        raise Refused(400, "Say who you are in manager: id, name and computer")
    really(me)
    with crew._lock:
        found = crew.records()
        ident = _text(me, "id")
        ref = crew.full(ident, place(_text(me, "computer"))) if ":" in ident else own(ident, _text(me, "computer"))
        known = None
        try:
            known = find(found, ref)
        except Refused as e:
            if e.code != 404 or ident.startswith("kept:"):
                raise
        if not known and not _text(me, "computer"):
            raise Refused(400, "Say which computer you run on. Known: " + ", ".join(d["name"] for d in crew.known_computers()))
        if not known:
            known = crew.blank(ref, now)
            found.append(known)
        top = known
        tell(top, me, now, computer=_text(me, "computer"))
        touched, by_key, gone = [top], {slug(k): top for k in (ident, top["name"]) if k and ":" not in k}, []
        for item in team:
            key = _text(item, "id") or _text(item, "name")
            ref = crew.full(key, place(_text(item, "computer") or top["said"]["computer"])) if ":" in _text(item, "id") else own(key, top["id"])
            r = crew._of(found, ref)
            if not r:
                r = crew.blank(ref, now)
                found.append(r)
            if r in touched:
                raise Refused(400, "%s is in this call twice. Give each agent its own id" % key)
            touched.append(r)
            tell(r, item, now, "starting", top["said"]["computer"])
            by_key.update({slug(r["name"]): r, slug(key): r})
        for r, item in zip(touched, [me] + team):
            if item.get("runs_as"):
                gone += settle(found, r, _text(item, "runs_as"))
        if "reports_to" in me:
            above = _text(me, "reports_to")
            put(found, top, find(found, above)["id"] if above else "")
        for r, item in zip(touched[1:], team):
            above = _text(item, "reports_to")
            if above or not r["boss"]:
                put(found, r, (":" not in above and by_key.get(slug(above)) or find(found, above, top["id"]))["id"] if above else top["id"])
        for r in touched[1:]:   # a subagent runs in its boss's CLI
            boss = crew._of(found, r["boss"]) if r["boss"] and r["said"]["inside"] and not r["said"]["agent"] else None
            r["said"]["agent"] = (boss["said"] or boss["last"] or {}).get("agent", "") if boss else r["said"]["agent"]
        write(found, touched, gone)
    return "Your hierarchy is on the server, and the user can see it:\n%s\n%s" % (crew.outline(top["id"]), "Keep it true with update_agents and check_in, and use these ids.")


def really(me):
    """Is this manager's id one that nobody else has, and that Idlebeat finds again when it sees the session? Agents like to make one up."""
    ident, cli = _text(me, "id"), CLIS.get(_text(me, "agent", 40).lower(), _text(me, "agent", 40).lower())
    kind = ident.split(":")[0] if ":" in ident else cli
    if ident and (kind not in SESSION or re.fullmatch(kind + ":" + UUID, ident) or re.fullmatch(r"me-[0-9a-f]{8}", ident)):
        return
    if kind in SESSION:
        raise Refused(400, "That isn't your session id. Run echo $%s in your shell and call this again with the id %s:<its output>. "
                           "Only if you have no shell, use the id me-%s" % (SESSION[kind], kind, secrets.token_hex(4)))
    raise Refused(400, "Give yourself an id in manager that nobody else would use, for example me-" + secrets.token_hex(4))


def write(found, touched, gone=()):
    if len(found) > crew.MAX_NODES:
        raise Refused(409, "The hierarchy is full. Take finished agents out with remove_agents")
    crew.forget(gone)
    for r in touched:
        crew.save(r)
        if r["result"] in ("failed", "down") and r["ended"] == r["said"]["at"]:   # said just now
            crew.fell(r, (r["note"] or ("It stopped with an error." if r["result"] == "failed" else "Its manager says it is gone.")))


def update(args):
    items, now, manager = _items(args, "agents"), time.time(), _text(args, "manager")
    if not items:
        raise Refused(400, "Say what changed, in agents")
    with crew._lock:
        found, touched, gone = crew.records(), [], []
        for item in items:
            r = find(found, item.get("id"), manager)
            tell(r, item, now, computer=home(found, r))
            touched.append(r)
        for r, item in zip(touched, items):
            if item.get("runs_as"):
                gone += settle(found, r, _text(item, "runs_as"))
            if "reports_to" in item:
                above = _text(item, "reports_to")
                put(found, r, find(found, above, manager)["id"] if above else "")
        write(found, list({r["id"]: r for r in touched}.values()), gone)
        missing = quiet(found, find(found, manager) if manager else root(found, touched[0]), now)
    kept = [r["name"] or r["id"] for r, item in zip(touched, items) if r["pinned"] and "reports_to" in item]
    return "Updated %s.%s%s" % (", ".join(dict.fromkeys(r["name"] or r["id"] for r in touched)),
                                " The user chose who %s reports to, so that stays." % ", ".join(kept) if kept else "", missing)


def check_in(args):
    now = time.time()
    with crew._lock:
        found = crew.records()
        me = find(found, args.get("agent"))
        tell(me, {k: args[k] for k in ("progress", "state", "next_word_in") if k in args}, now, computer=home(found, me))
        touched = [me]
        if args.get("team") is True:
            for r in under(found, me):
                if r["said"] and not r["job"] and r["result"] not in OVER[:2]:
                    tell(r, dict(next_word_in=me["said"]["every"]), now)
                    touched.append(r)
        write(found, touched)
        missing = quiet(found, me, now)
    return "Noted%s. The next word is due in %d min.%s" % (" for %d agents" % len(touched) if len(touched) > 1 else "", me["said"]["every"], missing)


def done(args):
    ok, note = args.get("ok") is not False, _text(args, "note", 400)
    with crew._lock:
        found = crew.records()
        r = find(found, args.get("agent"), _text(args, "manager"))
        others = [x for x in under(found, r) if not x["ended"]] if args.get("team") is True else []
        if not crew._of(crew.records(), r["id"]):
            crew.save(r)
        crew.done(r["id"], ok, note)
        for x in others:
            crew.done(x["id"])
        left = [x["name"] or x["id"] for x in under(crew.records(), r) if not x["ended"]] if not others else []
    return "Noted.%s" % (" Still open below it: %s." % ", ".join(left[:12]) if left else "")


def remove(args):
    names = args.get("agents") if args.get("agents") is not None else []
    if not isinstance(names, list) or len(names) > MOST:
        raise Refused(400, "agents must be a list of ids")
    with crew._lock:
        found, manager = crew.records(), _text(args, "manager")
        gone = [find(found, n, manager) for n in names]
        if args.get("finished") is True:
            if not manager:
                raise Refused(400, "Say whose finished agents, in manager")
            gone += [r for r in under(found, find(found, manager)) if r["ended"]]
        if not gone:
            return "Nobody to remove."
        ids = {r["id"] for r in gone}
        for r in found:   # whoever worked for them works for their boss now
            seen = set()
            above = crew._of(found, r["boss"]) if r["boss"] else None
            while r["id"] not in ids and above and above["id"] in ids and above["id"] not in seen:
                seen.add(above["id"])
                r["boss"] = above["boss"]
                crew.save(r)
                above = crew._of(found, r["boss"]) if r["boss"] else None
        crew.forget(ids)
    return "Removed %d from the tree." % len(ids)


def show(args):
    below = _text(args, "below")
    return crew.outline(find(crew.records(), below)["id"] if below else "")


def link(args):
    return "Linked. Its id is " + crew.add(*(_text(args, k, 400) for k in ("agent", "boss", "name", "role", "task")))["id"]


TOOLS = dict(build_hierarchy=build, update_agents=update, check_in=check_in, agent_done=done, remove_agents=remove, list_agents=show, link_agent=link)


# ---------------------------------------------------------------- reading the tree

def under(found, top):
    """Every record below one."""
    out, level = [], [top]
    while level:
        level = [r for r in found if r["boss"] and r is not top and r not in out and any(crew._of([b], r["boss"]) for b in level)]
        out += level
    return out


def root(found, r):
    seen = set()
    while r["boss"] and r["id"] not in seen:
        seen.add(r["id"])
        r = crew._of(found, r["boss"]) or dict(r, boss="")
    return r


def home(found, r):
    """The computer an agent runs on when nobody says: where it was seen, else its boss's."""
    if r["last"]:
        return next((d["name"] for d in crew.known_computers() if d["id"] == r["last"]["device"]), "")
    boss = crew._of(found, r["boss"]) if r["boss"] else None
    return boss["said"]["computer"] if boss and boss["said"] else ""


def quiet(found, top, now):
    """A reminder of who in a team hasn't been heard from."""
    late = [r for r in under(found, top) if r["said"] and not r["ended"] and not r["job"] and crew.standing(r, now) == "offline"]
    return "" if not late else " Not heard from: %s. If they still run, call check_in with team; else say what became of them." % ", ".join(
        "%s (%s)" % (r["name"] or r["id"], crew.ago(now - r["said"]["at"])) for r in late[:12])
