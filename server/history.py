"""Every session the agents on this computer have kept, newest first: the running ones and the ones that ended."""
import re
import sys
import time

import agents
import places
from agents.base import OWN_RUNS

PAGE = 60
FRESH = 4          # seconds an answer is good for (typing in the search box asks again and again)

_seen = (0, [])


def everything():
    global _seen
    if time.time() - _seen[0] < FRESH:
        return _seen[1]
    found = []
    for agent in agents.everyone():
        try:
            found += agent.past()
        except Exception as e:   # one CLI's broken files must not hide the others'
            print("history of %s: %s" % (agent.id, e), file=sys.stderr)
    found = [e for e in found if OWN_RUNS not in e.prompt[:80]]   # runs that only summarised another session
    found.sort(key=lambda e: e.updated, reverse=True)
    _seen = (time.time(), found)
    return found


def forget():
    global _seen
    _seen = (0, [])


def find(key):
    """The conversation with this key ("claude:<session id>"), or None."""
    provider, _, session = key.partition(":") if isinstance(key, str) else ("", "", "")
    agent = agents.get(provider)
    if not agent or not session:
        return None
    try:
        return agent.find(session)
    except (OSError, ValueError):
        return None


def title_of(e):
    """A session that began with a hand-over is named after that, not after the long prompt that started it."""
    handed = re.match(r"You're taking over a coding session that was running in (.+?)(?: and stopped: |\. The conversation|$)", e.title)
    return "Handed over from " + handed.group(1) if handed else e.title


def describe(e, live):
    agent = agents.get(e.agent)
    key = e.agent + ":" + e.session
    _, why = places.usable(e.cwd) if e.cwd else (None, "Idlebeat doesn't know its folder")
    return dict(key=key, provider=e.agent, session=e.session, cwd=e.cwd, title=title_of(e), prompt=e.prompt, created=e.created, updated=e.updated,
                size=e.size, one_shot=e.headless, model=e.model, model_name=agent.model_name(e.model) if e.model else "", effort=e.effort,
                context=dict(used=e.used, window=e.window, percent=min(100, round(e.used * 100 / e.window)) if e.window else 0),
                pid=live.get(key, 0), resume=agent.can_resume and not why, fork=agent.can_fork and not why, why=why)


def search(provider="", query="", one_shot=False, offset=0, limit=PAGE, live=None):
    """A page of the history. `live` maps the keys of running sessions to their pids."""
    words = query.lower().split()
    found = []
    counts = {}
    hidden = 0
    for e in everything():
        if words and not all(w in " ".join((e.title, e.prompt, e.cwd, e.model, agents.name(e.agent))).lower() for w in words):
            continue
        if e.headless and not one_shot:
            hidden += provider in ("", e.agent)
            continue
        counts[e.agent] = counts.get(e.agent, 0) + 1
        if provider in ("", e.agent):
            found.append(e)
    page = found[offset:offset + limit]
    return dict(items=[describe(e, live or {}) for e in page], total=len(found), counts=counts, hidden=hidden,
                more=offset + limit < len(found))


def folders(most=12):
    """The folders worked in lately, newest first, where a new session could start."""
    out = []
    for cwd in dict.fromkeys(e.cwd for e in everything() if e.cwd):
        if len(out) < most and places.usable(cwd)[0]:
            out.append(cwd)
    return out
