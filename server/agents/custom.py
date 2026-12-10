"""Any other agent CLI, described in the app: a name, a command, and how it takes a model.

Idlebeat can't read these CLIs' own files, so it keeps what their terminal showed instead (see sessions.py):
that is what a hand-over to another agent passes on, and what the history shows once they have ended.
"""
import os
import re
import shlex
import shutil
from pathlib import Path

import state
from agents.base import Agent, INTERPRETERS, Past, Ref, model, mtime
from transcript import Log, one_line

IDENT = re.compile(r"[a-z][a-z0-9-]{1,23}")
COLORS = ("#8fd3ff", "#ffb38a", "#a8e6a1", "#ff9eb5", "#d6c27a", "#9fb4ff")
# Commands that run something else: which process is the session has to come from what they run.
RUNNERS = {"sh", "bash", "zsh", "fish", "dash", "env", "sudo", "ssh", "tmux", "docker", "npx", "bunx", "pnpx", "uvx", "pipx", "npm", "uv"}
SCREEN = 60000   # characters of terminal kept as the conversation

# Filled in by one tap in the app. Only what each CLI documents; everything can be changed before saving.
PRESETS = [
    dict(id="qwen", name="Qwen Code", command="qwen", model_args="-m {model}", prompt_args="-i {prompt}", compact="/compress"),
    dict(id="copilot", name="GitHub Copilot CLI", command="copilot", model_args="--model {model}", compact="/compact"),
    dict(id="aider", name="Aider", command="aider", model_args="--model {model}", effort_args="--reasoning-effort {effort}",
         efforts=["low", "medium", "high"]),
    dict(id="cursor-agent", name="Cursor CLI", command="cursor-agent", model_args="--model {model}"),
    dict(id="goose", name="Goose", command="goose session"),
    dict(id="crush", name="Crush", command="crush"),
]


def clean(spec, taken=()):
    """A checked copy of what the app sent, or ValueError with a message for the person who typed it."""
    if not isinstance(spec, dict):
        raise ValueError("Describe the agent")

    def line(key, most, label):
        value = spec.get(key) or ""
        if not isinstance(value, str) or len(value) > most or any(ord(c) < 32 for c in value):
            raise ValueError(label + " should be one line of at most %d characters" % most)
        return value.strip()

    def words(key, most, label):
        value = spec.get(key) or []
        if isinstance(value, str):
            value = re.split(r"[,\n]", value)
        if not isinstance(value, list) or len(value) > most or not all(isinstance(v, str) and len(v) <= 120 for v in value):
            raise ValueError(label + " should be a list of at most %d names" % most)
        return [v.strip() for v in value if v.strip()]

    out = dict(name=line("name", 40, "The name"), command=line("command", 400, "The command"))
    if not out["name"]:
        raise ValueError("Give the agent a name")
    ident = line("id", 24, "The id") or re.sub(r"[^a-z0-9]+", "-", out["name"].lower()).strip("-")[:24]
    if not IDENT.fullmatch(ident):
        raise ValueError("The name needs to start with a letter and have at least two letters or digits")
    if ident in taken:
        raise ValueError("There is already an agent called " + ident)
    out["id"] = ident
    try:
        argv = shlex.split(out["command"])
    except ValueError:
        raise ValueError("The command has a quote that isn't closed")
    if not argv:
        raise ValueError("Give the command that starts it, for example aider --dark-mode")
    for key, hole in (("model_args", "{model}"), ("effort_args", "{effort}"), ("prompt_args", "{prompt}")):
        value = line(key, 200, "The options")
        try:
            shlex.split(value)
        except ValueError:
            raise ValueError("The options have a quote that isn't closed")
        if value and hole not in value:
            raise ValueError("Write %s where the %s goes, for example --%s %s" % (hole, hole.strip("{}"), hole.strip("{}"), hole))
        out[key] = value
    out["models"] = words("models", 60, "The models")
    out["efforts"] = words("efforts", 12, "The effort levels")
    out["compact"] = line("compact", 60, "The compact command")
    out["process"] = line("process", 60, "The process name")
    first = Path(argv[0]).name
    if not out["process"] and (first in RUNNERS or (INTERPRETERS.match(first) and not any(not a.startswith("-") for a in argv[1:]))):
        raise ValueError("%s runs something else: give the name of that program as the process name" % first)
    color = line("color", 7, "The colour")
    out["color"] = color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else COLORS[sum(map(ord, ident)) % len(COLORS)]
    return out


class Custom(Agent):
    custom = True

    def __init__(self, spec):
        self.spec = spec
        self.id, self.name, self.color = spec["id"], spec["name"], spec["color"]
        self.short = spec["name"]
        self.words = shlex.split(spec["command"])
        self.command = Path(self.words[0]).name
        self.vendor = self.command
        self.compact_command = spec.get("compact", "")
        self.efforts = tuple(spec.get("efforts") or ())
        script = next((w for w in self.words[1:] if not w.startswith("-")), "") if INTERPRETERS.match(self.command) else ""
        self.process = spec.get("process") or Path(script).name or self.command

    def which(self):
        return shutil.which(os.path.expanduser(self.words[0]))

    def owns(self, executable, argv):
        name = Path(executable).name
        if INTERPRETERS.match(name.lower()):   # node /usr/bin/qwen, python3 -m aider
            return any(Path(a).name == self.process or "/%s/" % self.process in a for a in argv[:3])
        return name == self.process

    def mode(self, args):
        return "interactive"

    def _fill(self, key, **values):
        words = shlex.split(self.spec.get(key) or "")
        for name, value in values.items():
            words = [w.replace("{" + name + "}", value) for w in words]
        return words

    def argv(self, prompt="", resume="", fork=False, model="", effort=""):
        out = self.program() + self.words[1:]
        if model:
            out += self._fill("model_args", model=model)
        if effort:
            out += self._fill("effort_args", effort=effort)
        return out + (self._fill("prompt_args", prompt=prompt) if prompt and not self.types_prompt() else [])

    def types_prompt(self):
        return not self.spec.get("prompt_args")

    def models(self):
        return [model(m, efforts=self.efforts) for m in self.spec.get("models") or []] if self.spec.get("model_args") else []

    # ------------------------------------------------------------ sessions: the terminal, as Idlebeat saw it

    def locate(self, row):
        name = row.get("tmux") or ""
        return Ref(self.id, name, state.screen_file(name) if name else None, row.get("cwd") or "", partial=True)

    def find(self, session):
        run = state.run(session)
        path = state.screen_file(session)
        if not run or run["agent"] != self.id or not path.is_file():
            return None
        return Ref(self.id, session, path, run["cwd"], run["title"], partial=True)

    def past(self):
        out = []
        for run in state.runs(self.id):
            path = state.screen_file(run["name"])
            if path.is_file():
                out.append(Past(self.id, run["name"], run["cwd"], one_line(run["title"] or self.name + " session", 120), one_line(run["title"], 240),
                                path=path, created=run["started"], updated=mtime(path), size=path.stat().st_size, model=run["model"], effort=run["effort"]))
        return out

    def log(self, ref):
        log = Log()
        try:
            screen = ref.path.read_text(errors="replace").rstrip()[-SCREEN:] if ref.path else ""
        except OSError:
            screen = ""
        run = state.run(ref.session) if ref.session else None
        if run and run["title"]:
            log.add("user", run["title"], run["started"])
        if screen:
            log.items.append(dict(role="screen", text=screen, at=None))
        return log, []

    def last_prompt(self, ref):
        run = state.run(ref.session) if ref.session else None
        return run["title"] if run else ""

    def usage(self, ref):
        run = state.run(ref.session) if ref.session else None
        return dict(used=0, window=0, model=run["model"], effort=run["effort"]) if run else {}

    def describe(self):
        return dict(super().describe(), spec=self.spec)
