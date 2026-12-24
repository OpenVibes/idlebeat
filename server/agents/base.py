"""What Idlebeat needs to know about an agent CLI. One subclass per CLI, in this folder.

An adapter answers four kinds of question:

  the program     is this process one of mine? how is a session started, reopened, forked?
  its models      which models and effort levels does it offer, and which are the defaults?
  its sessions    which conversation is this process in? which older ones are there? what was said?
  its context     how full is a conversation's context window, and how is it compacted?

Everything has a default, so an adapter only says what its CLI can do. Nothing outside this folder names a CLI.
"""
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import places
import transcript

INTERPRETERS = re.compile(r"^(node|nodejs|bun|deno|python[\d.]*)$")
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
OWN_RUNS = "Summarise a coding session so that another coding agent"   # how a compaction's own prompt starts
asking = False           # True in the running service: only there may a CLI be started just to ask it something
MODEL_WORD = re.compile(r"^[A-Za-z0-9][\w.:/\[\]-]{0,79}$")
SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{5,79}$")


@dataclass
class Ref:
    """One conversation of an agent: a running session's, or an older one's."""
    agent: str
    session: str = ""                    # the CLI's own id
    path: Optional[Path] = None          # the transcript, when it is a file
    cwd: str = ""
    title: str = ""
    status: str = ""                     # the CLI's own word for what it is doing
    since: float = 0                     # only what was said after this (CLIs whose file holds several sessions)
    partial: bool = False                # only the user's prompts are known
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def key(self):
        return self.agent + ":" + self.session if self.session else ""


@dataclass
class Past:
    """An older session, as the history lists it."""
    agent: str
    session: str
    cwd: str = ""
    title: str = ""
    prompt: str = ""                     # the newest prompt
    created: float = 0
    updated: float = 0
    size: int = 0
    headless: bool = False               # a one-shot run (claude -p, codex exec)
    model: str = ""
    effort: str = ""
    used: int = 0
    window: int = 0
    path: Optional[Path] = None


def model(ident, name="", note="", efforts=(), default_effort="", window=0):
    return dict(id=ident, name=name or ident, note=note, efforts=list(efforts), default_effort=default_effort, window=window)


class Agent:
    id = ""
    name = ""            # Claude Code
    short = ""           # Claude
    vendor = ""          # Anthropic
    color = "#9097a3"
    command = ""         # the executable
    custom = False
    markers = ()         # parts of a script path that mean this CLI (node …/@openai/codex/bin/codex.js)
    headless_flags = frozenset()
    headless_commands = frozenset()
    not_sessions = frozenset()   # subcommands that are background services, not sessions
    value_flags = frozenset({"-m", "--model"})   # options followed by a value, where a subcommand can come after options
    efforts = ()         # effort levels, for models that don't list their own
    can_resume = False   # reopen an ended session with its full context
    can_fork = False     # open a copy of a session with its full context
    can_summarise = False   # can run once, headless, to compact another session
    asks_limit = False   # its limit isn't in its files: it is asked while one of its sessions runs
    slow_models = False  # asking for the models starts the CLI: do it in the background
    compact_command = "" # typed into a running session to compact it in place
    compact_notes = False   # ... and it takes a word on what to keep

    # ------------------------------------------------------------ the program

    def which(self):
        return shutil.which(self.command or self.id)

    def owns(self, executable, argv):
        """Is this process a session of mine?"""
        command = self.command or self.id
        name = Path(executable).name.lower()
        name = name[:-4] if name.endswith(".exe") else name   # npm packages ship the Linux binary as opencode.exe, too
        mine = name == command
        if not mine and INTERPRETERS.match(name) and argv:
            script = argv[1] if len(argv) > 1 else ""
            mine = argv[0] == command or Path(script).name == command or any(m in script for m in self.markers)
        return mine and not (len(argv) > 1 and argv[1] in self.not_sessions)

    def named(self, args):
        """The conversation a command line names, '' when it names none."""
        return ""

    def told(self, args):
        """The model and effort the command line asks for: a dict with only what it says."""
        out = {}
        for i, a in enumerate(args):
            name, _, value = a.partition("=")
            word = {"--model": "model", "-m": "model", "--effort": "effort"}.get(name)
            value = value or (args[i + 1] if a == name and i + 1 < len(args) else "")
            if word and word not in out and MODEL_WORD.match(value):
                out[word] = value
        return out

    def subcommand(self, args):
        """The first word that isn't an option: codex -c key=value exec -> exec."""
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in self.value_flags else 1
        return args[i] if i < len(args) else ""

    def mode(self, args):
        """'headless' for one-shot runs, 'ide' for editor integrations, else 'interactive'. Only flags are looked at."""
        if self.headless_commands and self.subcommand(args) in self.headless_commands:
            return "headless"
        flags = set(args)
        if flags & self.headless_flags:
            return "headless"
        if "--input-format" in flags or "--ide" in flags or any(a.startswith("--input-format=") for a in args):
            return "ide"
        return "interactive"

    def program(self):
        """argv[0..] of the CLI, inside agent-jail on a server that sandboxes its agents."""
        exe = self.which()
        if not exe:
            raise ValueError(self.name + " isn't installed here")
        jail = places.jail()
        if jail and Path(exe).parent != jail.parent / "bin":   # the shims in there already go through it
            return [str(jail), exe]
        return [exe]

    def argv(self, prompt="", resume="", fork=False, model="", effort=""):
        """The command line of an interactive session."""
        return self.program() + ([prompt] if prompt else [])

    def types_prompt(self):
        """The first prompt can't be given on the command line: type it once the CLI is up."""
        return False

    def retune(self, model="", effort=""):
        """How to change a running session's model and effort by typing into it, as [(line, what the screen then says)].
        Empty: the session is closed and reopened instead."""
        return []

    def at_start(self, resume="", model="", effort=""):
        """The same, for what the command line of a new session can't say."""
        return []

    # ------------------------------------------------------------ models

    def models(self):
        return []

    def remember(self, models):
        """The models found last time, for adapters that can only ask in the background (slow_models)."""

    def default(self):
        """dict(model, effort) the CLI uses when it isn't told."""
        return dict(model="", effort="")

    def model_name(self, ident):
        return ident

    def window(self, ident):
        """The context window of a model in tokens, 0 when unknown."""
        return 0

    # ------------------------------------------------------------ sessions

    def locate(self, row):
        """The conversation a running session is in, or None."""
        return None

    def find(self, session):
        """An older conversation by its id, or None."""
        return None

    def past(self):
        """Every conversation this CLI has kept, as Past entries."""
        return []

    def log(self, ref):
        """What was said: (transcript.Log, subagents)."""
        return transcript.Log(), []

    def subagent_log(self, ref, ident):
        raise KeyError("Unknown subagent")

    def last_prompt(self, ref):
        log, _ = self.log(ref)
        prompts = [m["text"] for m in log.items if m["role"] == "user"]
        return transcript.clip(prompts[-1], 240) if prompts else ""

    def running_subagents(self, ref):
        return 0

    def subagents(self, ref):
        """The subagents of a conversation, without reading all of it: dicts with id, description, model, status, last."""
        return []

    def about(self, row, ref):
        """What only this CLI knows about a running session: dict(title, boss, aliases, account), all optional.
        `boss` is the session it was started from, `account` dict(id, label, plan) whose usage it counts against."""
        return {}

    def accounts(self):
        """The accounts this CLI knows by name: {id: e-mail}."""
        return {}

    def limits(self):
        """What the CLI's own files say about its usage limit: dict(account, plan, at, windows), or None.
        A window is dict(title, minutes, used in percent, resets_at)."""
        return None

    def status(self, row):
        """The CLI's own word for a running session (busy, idle, or waiting for the user), None if it has none."""
        return None

    def status_stamp(self, row):
        return None

    # ------------------------------------------------------------ context

    def usage(self, ref):
        """dict(used, window, model, effort): what fills the context of a conversation. 0 / '' when unknown."""
        return {}

    def summarise(self, task, file, out, model="", effort=""):
        """(argv, stdin) of a headless run that reads the transcript in `file` and prints a summary."""
        raise ValueError(self.name + " can't compact other sessions")

    # ------------------------------------------------------------ for the apps

    def describe(self):
        return dict(id=self.id, name=self.name, short=self.short or self.name, vendor=self.vendor, color=self.color,
                    custom=self.custom, installed=bool(self.which()), resume=self.can_resume, fork=self.can_fork,
                    switch=self.can_switch(), compact=bool(self.compact_command), compact_notes=self.compact_notes,
                    summarise=self.can_summarise)

    def can_switch(self):
        """The model or effort of a running session can be changed (by reopening it in place)."""
        return self.can_resume


def flag(prompt):
    """A prompt that can't be mistaken for an option."""
    return ["--", prompt] if prompt.startswith("-") else [prompt]


def sorted_efforts(found) -> List[str]:
    return sorted(set(found), key=lambda e: EFFORTS.index(e) if e in EFFORTS else len(EFFORTS))


def read_json(path):
    import json
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0
