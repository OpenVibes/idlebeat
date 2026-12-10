"""Deciding how a new session starts: which agent, where, with which model, continuing from what.

A Plan says it all; sessions.py runs one in tmux on a server, local.py in Terminal on a Mac.
"""
import re
from dataclasses import dataclass
from pathlib import Path

import agents
import conversation
import history
import places

MODEL = re.compile(r"[A-Za-z0-9][\w.:/@+\[\]-]{0,119}")
EFFORT = re.compile(r"[a-z]{2,12}")
MAX_PROMPT = 100000


class Refused(Exception):
    """Something the person asked for can't be done: an HTTP status and a sentence saying why."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code, self.why = code, why


@dataclass
class Plan:
    agent: object
    folder: Path
    prompt: str = ""
    resume: str = ""        # reopen this conversation of the CLI
    fork: bool = False      # ... as a copy
    model: str = ""
    effort: str = ""
    title: str = ""
    file: str = ""          # the hand-over notes it starts from
    copy: str = ""          # a first prompt that couldn't be passed on, for the person to paste


def agent_for(ident):
    agent = agents.get(ident)
    if not agent:
        raise Refused(400, "Unknown agent")
    if not agent.which():
        raise Refused(400, agent.name + " isn't installed here")
    return agent


def options(data):
    model, effort = data.get("model") or "", data.get("effort") or ""
    if not isinstance(model, str) or (model and not MODEL.fullmatch(model)):
        raise Refused(400, "That isn't a model name")
    if not isinstance(effort, str) or (effort and not EFFORT.fullmatch(effort)):
        raise Refused(400, "That isn't an effort level")
    return model, effort


def words(data, key, most=MAX_PROMPT):
    value = data.get(key) or ""
    if not isinstance(value, str) or len(value) > most:
        raise Refused(400, "That text is too long")
    return value.strip()


def folder_for(value):
    folder, why = places.usable(value)
    if not folder:
        raise Refused(400, why)
    return folder


def fresh(data):
    """A new session with nothing to continue."""
    model, effort = options(data)
    prompt = words(data, "prompt")
    return Plan(agent_for(data.get("provider")), folder_for(data.get("cwd")), prompt, model=model, effort=effort, title=prompt)


def source(data, rows):
    """The conversation a request is about: {pid} of a running session or {key} of an older one.
    Returns (ref, row or None)."""
    if data.get("key"):
        ref = history.find(data["key"])
        if not ref:
            raise Refused(404, "That session is gone")
        return ref, next((r for r in rows if _key(r) == ref.key), None)
    try:
        pid = int(data.get("pid"))
    except (TypeError, ValueError):
        raise Refused(404, "That session has ended")
    row = next((r for r in rows if r["pid"] == pid), None)
    if not row:
        raise Refused(404, "That session has ended")
    return conversation.ref_of(row), row


def _key(row):
    ref = conversation.ref_of(row)
    return ref.key if ref else ""


def live(rows):
    """{key: pid} of the running sessions."""
    return {k: r["pid"] for k, r in ((_key(r), r) for r in rows) if k}


def onward(data, rows):
    """A session that continues from another one:

    resume   the same conversation, reopened in its own CLI (older sessions only)
    fork     a copy of it, in its own CLI
    handoff  any agent: it reads the conversation from a file first
    """
    agent = agent_for(data.get("provider"))
    mode = data.get("mode") or "handoff"
    model, effort = options(data)
    note = words(data, "note", 20000)
    ref, row = source(data, rows)
    cwd = row["cwd"] if row else ref.cwd
    if mode in ("resume", "fork"):
        if agent.id != ref.agent or not (agent.can_resume if mode == "resume" else agent.can_fork) or not (ref.session and ref.path):
            raise Refused(400, "Only the same CLI can %s a session with its full context" % ("reopen" if mode == "resume" else "fork"))
        if mode == "resume" and row:
            raise Refused(409, "That session is open right now")
        # A CLI only finds its conversation in the folder it belongs to.
        return Plan(agent, folder_for(cwd), note, ref.session, mode == "fork", model, effort, ref.title)
    if mode != "handoff":
        raise Refused(400, "Unknown way to continue")
    folder = folder_for(data.get("cwd") or cwd)
    convo = conversation.of(row, limit=None) if row else conversation.read(ref, limit=None)
    if not convo["messages"]:
        raise Refused(409, "Idlebeat found nothing said in that session yet")
    file = conversation.handoff_file(folder, dict(convo, cwd=cwd))
    prompt = conversation.handoff_prompt(convo["name"], ".idlebeat/" + file.name, convo.get("limit"), note)
    return Plan(agent, folder, prompt, model=model, effort=effort, title=ref.title or "", file=str(file))
