"""The agents Idlebeat knows: the built-in adapters, plus the ones added in the app.

Everything else asks here. To support another CLI for good, write an adapter (see base.py) and list it in BUILTIN.
"""
import threading
import time

import state
from agents.agy import Agy
from agents.claude import Claude
from agents.codex import Codex
from agents.custom import PRESETS, Custom, clean
from agents.gemini import Gemini
from agents.opencode import OpenCode

BUILTIN = (Claude(), Codex(), Gemini(), Agy(), OpenCode())
MODELS_FOR = 6 * 3600   # seconds before a list of models is asked for again

_custom = None
_models = None
_lock = threading.RLock()
_asking = set()


def everyone():
    global _custom
    if _custom is None:
        _custom = _load()
    return BUILTIN + tuple(_custom)


def get(ident):
    return next((a for a in everyone() if a.id == ident), None) if isinstance(ident, str) else None


def name(ident):
    agent = get(ident)
    return agent.name if agent else str(ident)


def owner(executable, argv):
    """The agent a process belongs to, or None."""
    if ".app/Contents/MacOS/" in executable:
        # Desktop apps aren't sessions, except that Claude's runs Claude Code from its own claude.app bundle.
        if not executable.endswith("/claude.app/Contents/MacOS/claude"):
            return None
    return next((a for a in everyone() if a.owns(executable, argv)), None)


def installed():
    return [a.id for a in everyone() if a.which()]


def describe():
    return [a.describe() for a in everyone()]


# ---------------------------------------------------------------- models

def models(agent, wait=False):
    """The models an agent offers. CLIs that are slow to ask answer from what they said last time."""
    if not agent.slow_models:
        return agent.models()
    global _models
    with _lock:
        if _models is None:
            _models = state.read_json("models.json") or {}
        known = _models.get(agent.id) or {}
    if known.get("models"):
        agent.remember(known["models"])
    if agent.which() and time.time() - known.get("at", 0) > MODELS_FOR:
        if wait:
            return _ask(agent)
        with _lock:
            begin = agent.id not in _asking
            _asking.add(agent.id)
        if begin:
            threading.Thread(target=_ask, args=(agent,), daemon=True).start()
    return known.get("models") or []


def _ask(agent):
    found = []
    try:
        found = agent.models()
    except Exception as e:   # a CLI that isn't signed in, or is broken, only means an empty list
        print("models of %s: %s" % (agent.id, e))
    with _lock:
        _asking.discard(agent.id)
        if found or agent.id not in _models:
            _models[agent.id] = dict(at=time.time(), models=found)
        else:
            _models[agent.id]["at"] = time.time() - MODELS_FOR + 300   # try again in five minutes
        agent.remember(_models[agent.id]["models"])
        state.write_json("models.json", _models)
    return found


def catalog(wait=False):
    """Every agent with its models, effort levels and defaults, for the pickers."""
    out = []
    for a in everyone():
        here = a.which()
        found = models(a, wait) if here else []
        out.append(dict(a.describe(), models=found, efforts=list(a.efforts), default=a.default() if here else dict(model="", effort=""),
                        asking=a.id in _asking))
    return dict(agents=out, presets=[p for p in PRESETS if not get(p["id"])])


def forget_models():
    global _models
    with _lock:
        _models = {}


# ---------------------------------------------------------------- agents added in the app

def _load():
    found = state.read_json("agents.json")
    out = []
    for spec in found if isinstance(found, list) else []:
        try:
            out.append(Custom(clean(spec, [a.id for a in BUILTIN])))
        except ValueError:
            continue
    return out


def save(spec, editing=""):
    """Add an agent, or change one. Returns it; ValueError says what is wrong."""
    global _custom
    with _lock:
        others = [a for a in everyone() if a.id != editing or not a.custom]
        agent = Custom(clean(dict(spec, id=editing) if editing else spec, [a.id for a in others]))
        _custom = [a for a in _custom if a.id != agent.id] + [agent]
        state.write_json("agents.json", [a.spec for a in _custom])
    return agent


def remove(ident):
    global _custom
    with _lock:
        agent = get(ident)
        if not agent or not agent.custom:
            return False
        _custom = [a for a in _custom if a.id != ident]
        state.write_json("agents.json", [a.spec for a in _custom])
    return True


def reload():
    global _custom, _models
    _custom = _models = None
