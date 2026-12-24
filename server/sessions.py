"""The running sessions on a Linux server: finding them, and starting, switching, typing into and stopping the
ones that run in tmux."""
import secrets
import shlex
import subprocess
import threading
import time

import agents
import conversation
import places
import state
import transcript
from discovery import inventory, linux, output, process
from launch import Refused

LOCAL = False                # terminal.py is this module for a Mac
KEYS = {"enter": "Enter", "esc": "Escape", "up": "Up", "down": "Down", "left": "Left", "right": "Right", "tab": "Tab",
        "shift-tab": "BTab", "ctrl-c": "C-c", "1": "1", "2": "2", "3": "3", "y": "y", "n": "n"}
LONG = 6000                  # a longer first prompt is typed: tmux takes no command line over 16 KB
SETTLE = (.25, .35, .6)      # how long a CLI gets to fall over before it counts as started
SCREEN = 3000                # lines of terminal kept for CLIs whose own files Idlebeat can't read


_switched = {}               # sessions reopened with another model: {name: what its files said before}


def tmux(*args):
    return output("tmux", *args)


def target(name):
    return "=" + name + ":"


# ---------------------------------------------------------------- finding

def rows():
    found = inventory(linux())
    panes, about, roots = {}, {}, {}
    result = subprocess.run(["tmux", "list-panes", "-a", "-F",
                             "#{pane_tty}\t#{session_name}\t#{pane_pid}\t#{window_activity}\t#{pane_current_path}"],
                            capture_output=True, text=True, timeout=5)
    for line in result.stdout.splitlines():
        tty, name, *rest = line.split("\t")
        panes[tty] = name
        about[name] = [tty] + rest
        if rest and rest[0].isdigit():
            roots[int(rest[0])] = name
    live = set(panes.values())
    with state.database() as db:
        owned = {r[0] for r in db.execute("SELECT name FROM managed")}
        forked = {r[0] for r in db.execute("SELECT name FROM forks")}
        begun = {r[0]: r for r in db.execute("SELECT name, session, model, effort, title, agent, cwd, started FROM runs WHERE ended=0")}
        # Sessions that ended on their own are forgotten, so their names are never reused by mistake.
        if result.returncode in (0, 1):
            for name in owned - live:
                db.execute("DELETE FROM managed WHERE name=?", (name,))
                db.execute("DELETE FROM forks WHERE name=?", (name,))
                db.execute("UPDATE runs SET ended=? WHERE name=? AND ended=0", (time.time(), name))
    found += unseen(begun, owned, about, {panes.get(r["terminal"]) for r in found})
    for row in found:
        row["tmux"] = panes.get(row["terminal"], "")
        # A one-shot run has no terminal to type into, and one in a sandbox no terminal at all: the tmux session it is in all the same.
        row["pane"] = row["tmux"] or next((roots[p] for p in [row["pid"]] + row["parents"] if p in roots), "")
        row["managed"] = row["tmux"] in owned
        if row["tmux"]:
            row["where"] = "tmux"
        run = begun.get(row["tmux"])
        if run:
            if run[1] and row["tmux"] not in forked:
                row["resumed"] = run[1]
            row["first"] = run[4]
            # What it was started with: shown until its own files say what it really uses.
            row["asked"] = dict(model=run[2], effort=run[3], instead_of=_switched.get(row["tmux"]))
    return found


def unseen(begun, owned, about, seen):
    """Sessions of agents added in the app whose process doesn't look like the command it was started with."""
    out = []
    for name, run in begun.items():
        agent = agents.get(run[5])
        if name in seen or name not in owned or len(about.get(name, ())) < 4 or not (agent and agent.custom):
            continue
        tty, pid, activity, cwd = about[name][:4]
        row = process(int(pid), 0, agent.id, run[6] or cwd, tty, int(time.time() - run[7]), sandboxed=bool(places.jail()))
        row["active"] = time.time() - int(activity or 0) < 4   # its screen is changing
        out.append(row)
    return out


def find(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    return next((r for r in rows() if r["pid"] == pid), None)


def fork_of(row):
    """The session this one was forked from, '' when it wasn't."""
    if not row.get("tmux"):
        return ""
    with state.database() as db:
        found = db.execute("SELECT session FROM forks WHERE name=?", (row["tmux"],)).fetchone()
    return found[0] if found else ""


def status(row):
    """The CLI's own word for what a session is doing: busy, idle, or waiting for the user. None if it has none."""
    agent = agents.get(row.get("provider"))
    return agent.status(row) if agent else None


def stamp(row):
    agent = agents.get(row.get("provider"))
    return agent.status_stamp(row) if agent else None


def working(row):
    word = status(row)
    return word == "busy" if word else bool(row.get("active"))


# ---------------------------------------------------------------- starting

def command(agent, **options):
    return " ".join(shlex.quote(a) for a in agent.argv(**options))


def start(plan):
    """Run a plan in a new tmux session and return its name."""
    agent = plan.agent
    steps = agent.at_start(plan.resume, plan.model, plan.effort)
    typed = bool(plan.prompt) and (bool(steps) or agent.types_prompt() or len(plan.prompt) > LONG)
    name = agent.id + "-" + secrets.token_hex(3)
    line = command(agent, prompt="" if typed else plan.prompt, resume=plan.resume, fork=plan.fork, model=plan.model, effort=plan.effort)
    tmux("new-session", "-d", "-s", name, "-c", str(plan.folder), line, ";", "set-option", "-w", "-t", target(name), "remain-on-exit", "failed")
    with state.database() as db:
        db.execute("INSERT INTO managed VALUES (?)", (name,))
        if plan.fork:
            db.execute("INSERT OR REPLACE INTO forks VALUES (?,?)", (name, plan.resume))
        state.note_run(db, name, agent.id, str(plan.folder), "" if plan.fork else plan.resume, plan.model, plan.effort, plan.title)
    survived(name, agent)
    if typed or steps:
        threading.Thread(target=settle_in, args=(name, agent, steps, plan.prompt if typed else ""), daemon=True).start()
    return name


def survived(name, agent):
    """A CLI that falls over at once would leave nothing to look at: say what it printed instead."""
    for wait in SETTLE:
        time.sleep(wait)
        try:
            dead = str(tmux("display-message", "-p", "-t", target(name), "#{pane_dead}"))
        except subprocess.CalledProcessError:
            raise Refused(409, agent.name + " closed again right away. Try it in a terminal on the server")
        if dead == "1":
            said = [l.strip() for l in str(tmux("capture-pane", "-p", "-J", "-S", "-", "-t", target(name))).splitlines() if l.strip()]
            said = [l for l in said if not l.startswith("Pane is dead")]
            tmux("kill-session", "-t", "=" + name)
            raise Refused(409, agent.name + " couldn't start: " + (transcript.one_line(" ".join(said[-3:]), 300) or "it closed right away"))
    tmux("set-option", "-w", "-t", target(name), "remain-on-exit", "off")


def restart(row, model, effort, force=False):
    """Change the model or effort of a running session. Most CLIs are closed and reopened on the same conversation, in
    the same tmux session: their own /model commands would also change their defaults. See Agent.retune for the rest."""
    agent = agents.get(row["provider"])
    if not row.get("managed"):
        raise Refused(409, "Idlebeat can only do this in sessions it started. Use Continue to carry on in a new one, with another model")
    lines = agent.retune(model, effort)
    if not agent.can_resume and not lines:
        raise Refused(409, agent.name + " can't reopen a session, so its model can't change while it runs")
    if working(row) and not force:
        raise Refused(409, "It's working right now. Wait for it to finish, or switch anyway and cut it off")
    ref, name = conversation.ref_of(row), row["tmux"]
    if lines:
        before = conversation.fingerprint(agent, ref)
        follow(name, agent, lines)
        with state.database() as db:
            db.execute("UPDATE runs SET model=?, effort=? WHERE name=?", (model, effort, name))
        _switched[name] = before
        return name
    session = ref.session if ref and ref.path else ""
    if not session and (row.get("first") or (ref and agent.last_prompt(ref))):
        raise Refused(409, "Idlebeat can't tell which conversation this is yet. Try again in a moment")
    if session and any(r["pid"] != row["pid"] and getattr(conversation.ref_of(r), "key", "") == ref.key for r in rows()):
        raise Refused(409, "Two sessions look like the same conversation, so Idlebeat won't close one of them")
    before = conversation.fingerprint(agent, ref)
    tmux("respawn-pane", "-k", "-c", row["cwd"], "-t", target(name), command(agent, resume=session, model=model, effort=effort),
         ";", "set-option", "-w", "-t", target(name), "remain-on-exit", "failed")
    with state.database() as db:
        if session:
            db.execute("DELETE FROM forks WHERE name=?", (name,))
        db.execute("UPDATE runs SET session=?, model=?, effort=? WHERE name=?", (session, model, effort, name))
    _switched[name] = before
    survived(name, agent)
    return name


def stop(name):
    with state.database() as db:
        if not isinstance(name, str) or not db.execute("SELECT 1 FROM managed WHERE name=?", (name,)).fetchone():
            raise Refused(404, "Unknown managed session")
        tmux("kill-session", "-t", "=" + name)
        db.execute("DELETE FROM managed WHERE name=?", (name,))
        db.execute("UPDATE runs SET ended=? WHERE name=?", (time.time(), name))


# ---------------------------------------------------------------- typing and looking

def type_text(name, text, pause=.25):
    """Paste into a session's input box and press Enter."""
    buffer = "idlebeat-" + secrets.token_hex(4)
    # Through stdin: tmux takes no command line over 16 KB.
    subprocess.run(["tmux", "load-buffer", "-b", buffer, "-"], input=text.rstrip("\n").encode(), check=True, timeout=8)
    tmux("paste-buffer", "-d", "-p", "-b", buffer, "-t", target(name))
    time.sleep(pause)   # let the input box take the paste before Enter submits it
    tmux("send-keys", "-t", target(name), "Enter")


def follow(name, agent, steps):
    """Type an adapter's [(line, what the screen then says)] one by one. The last lines of the screen are where a CLI
    shows its settings; a picker can open anywhere."""
    for line, then in steps:
        type_text(name, line, .8)   # a picker filters its list first
        time.sleep(1.2)
        seen = [l for l in screen(name, 0).splitlines() if l.strip()]
        if not any(then in l for l in (seen if line.startswith("/") else seen[-5:])):
            for _ in range(2):
                tmux("send-keys", "-t", target(name), "Escape")
                time.sleep(.3)
            raise Refused(409, "%s didn't take %s. Choose it in the session's terminal" % (agent.name, line))


def settle_in(name, agent, steps, prompt, most=30):
    """What a new session can only be told in its input box: wait until its screen stops changing, then type it."""
    before, quiet, deadline = None, 0, time.time() + most
    try:
        while time.time() < deadline and quiet < 3:
            time.sleep(0.8)
            now = tmux("capture-pane", "-p", "-t", target(name)).strip()
            quiet = quiet + 1 if now and now == before else 0
            before = now
        try:
            follow(name, agent, steps)
        except Refused as e:
            print("%s: %s" % (name, e))
        if prompt:
            type_text(name, prompt)
    except (OSError, subprocess.SubprocessError):
        pass   # it ended while we waited


def press(name, key):
    if key not in KEYS:
        raise Refused(400, "Unknown key")
    tmux("send-keys", "-t", target(name), KEYS[key])


def screen(name, lines=80):
    return tmux("capture-pane", "-p", "-J", "-S", "-%d" % lines, "-t", target(name))


_kept = {}


def keep_screens(found):
    """Remember what the terminals of agents added in the app show: for them, that is the conversation."""
    for row in found:
        agent = agents.get(row["provider"])
        if not (agent and agent.custom and row.get("tmux") and row.get("managed")):
            continue
        try:
            seen = screen(row["tmux"], SCREEN).rstrip()
            if seen and _kept.get(row["tmux"]) != hash(seen):
                path = state.screen_file(row["tmux"])
                path.parent.mkdir(mode=0o700, exist_ok=True)
                path.write_text(seen)
                _kept[row["tmux"]] = hash(seen)
        except (OSError, subprocess.SubprocessError):
            continue


def compact_here(row, note=""):
    """Ask a running session to compact itself."""
    agent = agents.get(row["provider"])
    if not row.get("tmux"):
        raise Refused(409, "Idlebeat can only type into sessions that run in tmux")
    if not agent or not agent.compact_command:
        raise Refused(409, "This agent has no compact command")
    if working(row):
        raise Refused(409, "It's working right now. Compact it when it has finished")
    type_text(row["tmux"], (agent.compact_command + " " + " ".join(note.split())).strip() if agent.compact_notes else agent.compact_command)
