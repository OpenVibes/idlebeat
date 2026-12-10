"""OpenCode.

  ~/.local/share/opencode/opencode.db   every conversation (inside agent-jail's private home on a sandboxed server)
"""
import json
import re
import sqlite3
import subprocess

import places
import transcript
from agents.base import Agent, Past, Ref, SESSION_ID, model, sorted_efforts
from transcript import Log, clean_prompt, clip, iso, one_line, tool_line


def loads(value):
    try:
        found = json.loads(value) if value else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


class OpenCode(Agent):
    id = command = "opencode"
    name, short, vendor, color = "OpenCode", "OpenCode", "Any provider", "#f28fb8"
    markers = ("/opencode-ai/",)
    headless_commands = frozenset({"run"})
    not_sessions = frozenset({"serve", "web", "acp", "mcp", "auth", "providers", "models", "upgrade", "stats", "export", "import",
                              "session", "db", "debug", "completion", "agent", "github", "plugin"})
    can_resume = can_fork = can_summarise = slow_models = True
    compact_command = "/compact"

    def __init__(self):
        self._windows = {}

    def argv(self, prompt="", resume="", fork=False, model="", effort=""):
        out = self.program()
        if resume:
            out += ["--session", resume] + (["--fork"] if fork else [])
        return out + (["--model", model] if model else []) + (["--prompt", prompt] if prompt else [])

    def at_start(self, resume="", model="", effort=""):
        return self.retune(model if resume else "", effort)

    def retune(self, model="", effort=""):
        # A reopened session goes back to the model of its last message, whatever --model says: use its own pickers.
        # The last words on the screen are "Build · Big Pickle OpenCode · high".
        out = []
        if model:
            out += [("/models", "Select model"), (self.model_name(model), "· " + self.model_name(model))]
        if effort:
            out += [("/variants", "Select variant"), (effort, "· " + effort)]
        return out

    def summarise(self, task, file, out, model="", effort=""):
        argv = self.program() + ["run", "--agent", "plan"] + (["--model", model] if model else []) + (["--variant", effort] if effort else [])
        return argv + [task + "\n\nThe transcript is attached.", "--file", str(file)], ""

    # ------------------------------------------------------------ models

    def models(self):
        desktop = transcript.home() / "Desktop"
        run = subprocess.run(self.program() + ["models", "--verbose"], capture_output=True, text=True, timeout=60,
                             cwd=str(desktop if desktop.is_dir() else transcript.home()))
        out, decoder, at, words = [], json.JSONDecoder(), 0, run.stdout
        for m in re.finditer(r"^([\w.-]+/\S+)\n(?=\{)", words, re.M):
            if m.start() < at:
                continue
            try:
                about, at = decoder.raw_decode(words, m.end())
            except ValueError:
                continue
            limit = (about.get("limit") or {}).get("context") or 0
            variants = about.get("variants")
            price = about.get("cost") or {}
            free = not price.get("input") and not price.get("output") and about.get("providerID") == "opencode"
            out.append(model(m.group(1), about.get("name") or m.group(1), (about.get("providerID") or "") + (", free" if free else ""),
                             sorted_efforts(variants) if isinstance(variants, dict) else [], "", int(limit)))
        if not out:
            out = [model(line.strip()) for line in words.splitlines() if re.fullmatch(r"[\w.-]+/\S+", line.strip())]
        self.remember(out)
        return out

    def remember(self, models):
        self._windows = {m["id"]: m["window"] for m in models}
        self._names = {m["id"]: m["name"] for m in models}

    _names = {}

    def model_name(self, ident):
        return self._names.get(ident) or (ident or "").rsplit("/", 1)[-1]

    def window(self, ident):
        return self._windows.get(ident, 0)

    # ------------------------------------------------------------ sessions

    def databases(self):
        for base in (transcript.home(), transcript.home() / ".local/share/agent-jail/home"):
            path = base / ".local/share/opencode/opencode.db"
            if path.is_file():
                yield path

    def ask(self, path, query, *values):
        try:
            db = sqlite3.connect("file:%s?mode=ro" % str(path).replace("?", "%3f"), uri=True, timeout=2)
            try:
                return db.execute(query, values).fetchall()
            finally:
                db.close()
        except sqlite3.Error:
            return []

    def _ref(self, path, row):
        title = row[2] or ""
        return Ref(self.id, row[0], path, row[1] or "", "" if title.startswith("New session - ") else one_line(title, 120))

    def find(self, session):
        if not SESSION_ID.match(session or ""):
            return None
        for path in self.databases():
            for row in self.ask(path, "SELECT id, directory, title FROM session WHERE id = ?", session):
                return self._ref(path, row)
        return None

    def locate(self, row):
        cwd = row.get("cwd") or ""
        if row.get("resumed"):
            ref = self.find(row["resumed"])
            if ref:
                return ref
        found = []
        for path in self.databases():
            for s in self.ask(path, "SELECT id, directory, title, time_updated FROM session WHERE directory = ? AND parent_id IS NULL"
                                    " AND time_updated >= ?", cwd, int((transcript.started_at(row) - 5) * 1000)):
                found.append((s[3], s[0], path, s))
        found.sort(key=lambda f: f[:2], reverse=True)
        if len(found) > 1 and row.get("first"):   # several in this folder: the one that began with what this one was asked
            found = [f for f in found if self._first_prompt(f[2], f[1]) == row["first"]] or found
        return self._ref(found[0][2], found[0][3]) if found else Ref(self.id, cwd=cwd)

    def _first_prompt(self, path, session):
        for (part,) in self.ask(path, "SELECT p.data FROM message m JOIN part p ON p.message_id = m.id WHERE m.session_id = ?"
                                      " AND json_extract(m.data, '$.role') = 'user' AND json_extract(p.data, '$.type') = 'text'"
                                      " ORDER BY m.time_created, p.id LIMIT 1", session):
            return loads(part).get("text", "").strip()[:400]
        return ""

    def past(self):
        out = []
        for path in self.databases():
            for ident, cwd, title, created, updated in self.ask(path, "SELECT id, directory, title, time_created, time_updated FROM session"
                                                                      " WHERE parent_id IS NULL AND time_archived IS NULL"):
                ref = Ref(self.id, ident, path, cwd or "", title or "")
                prompt = self.last_prompt(ref)
                if not prompt:
                    continue
                use = self.usage(ref)
                out.append(Past(self.id, ident, cwd or "", one_line(prompt if not title or title.startswith("New session - ") else title, 120), one_line(prompt, 240), path=path,
                                created=iso(created) or 0, updated=iso(updated) or 0, model=use["model"], effort=use["effort"],
                                used=use["used"], window=use["window"]))
        return out

    def status(self, row):
        ref = self.locate(row)
        for (about,) in self.ask(ref.path, "SELECT data FROM message WHERE session_id = ? ORDER BY time_created DESC LIMIT 1", ref.session) if ref.path else []:
            about = loads(about)
            done = about.get("role") == "assistant" and ((about.get("time") or {}).get("completed") or about.get("error"))
            return "idle" if done else "busy"
        return None

    # ------------------------------------------------------------ what was said

    PARTS = ("SELECT m.id, m.data, p.data, p.time_created FROM message m JOIN part p ON p.message_id = m.id"
             " WHERE m.session_id = ? ORDER BY m.time_created, m.id, p.id")

    def log(self, ref):
        log, told = Log(), set()
        for ident, about, part, created in self.ask(ref.path, self.PARTS, ref.session) if ref.path else []:
            about, part, at = loads(about), loads(part), iso(created)
            kind = part.get("type")
            if kind == "text" and about.get("role") == "user":
                if not (part.get("synthetic") or part.get("ignored")):
                    log.add("user", clean_prompt(part.get("text", "")), at)
            elif kind == "text":
                log.add("note", "Conversation compacted", at, kind="compact", summary=clip(part.get("text", ""), 24000)) if about.get("summary") is True \
                    else log.add("agent", part.get("text", ""), at)
            elif kind == "tool":
                log.add("tool", tool_line(part.get("tool") or "tool", (part.get("state") or {}).get("input") or {}), at, tool=part.get("tool"))
            error = about.get("error")
            if isinstance(error, dict) and ident not in told:
                told.add(ident)
                said = (error.get("data") or {}).get("message") or error.get("name") or ""
                if not log.note_limit(said, at):
                    log.add("note", said, at, kind="error")
        return log, []

    def last_prompt(self, ref):
        if not ref.path:
            return ""
        for (part,) in self.ask(ref.path, "SELECT p.data FROM message m JOIN part p ON p.message_id = m.id WHERE m.session_id = ?"
                                          " AND json_extract(m.data, '$.role') = 'user' AND json_extract(p.data, '$.type') = 'text'"
                                          " ORDER BY m.time_created DESC, p.id LIMIT 8", ref.session):
            part = loads(part)
            prompt = "" if part.get("synthetic") else clean_prompt(part.get("text", ""))
            if prompt:
                return clip(prompt, 240)
        return ""

    # ------------------------------------------------------------ context

    def usage(self, ref):
        out = dict(used=0, window=0, model="", effort="")
        for (about,) in self.ask(ref.path, "SELECT data FROM message WHERE session_id = ? AND json_extract(data, '$.role') = 'assistant'"
                                           " ORDER BY time_created DESC LIMIT 6", ref.session) if ref.path else []:
            about = loads(about)
            tokens = about.get("tokens") or {}
            cache = tokens.get("cache") or {}
            used = sum(v for v in (tokens.get("input"), tokens.get("output"), tokens.get("reasoning"), cache.get("read"), cache.get("write"))
                       if isinstance(v, (int, float)))
            if not out["model"] and about.get("modelID"):
                out["model"] = (about.get("providerID") or "") + "/" + about["modelID"]
                out["effort"] = about.get("variant") if isinstance(about.get("variant"), str) and about["variant"] != "default" else ""
            if used:
                # A compaction's own message holds what it read, not what is left: its summary is all that stays.
                out["used"] = int(tokens.get("output") or 0) if about.get("summary") is True else int(used)
                break
        out["window"] = self.window(out["model"])
        return out
