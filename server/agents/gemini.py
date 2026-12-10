"""Gemini CLI.

  ~/.gemini/tmp/<project>/chats/session-*.json(l)   every conversation
  ~/.gemini/projects.json                           which folder <project> is
"""
import re
import subprocess

import transcript
from agents.base import Agent, Past, Ref, SESSION_ID, model, mtime, read_json
from transcript import Log, clean_prompt, iso, joined, one_line, tool_line

WINDOW = 1048576   # every Gemini model the CLI offers


class Gemini(Agent):
    id = command = "gemini"
    name, short, vendor, color = "Gemini CLI", "Gemini", "Google", "#7aa8ff"
    markers = ("@google/gemini-cli/",)
    headless_flags = frozenset({"-p", "--prompt"})
    can_resume = can_summarise = slow_models = True
    compact_command = "/compress"

    def __init__(self):
        self._past = transcript.ByFile()

    def argv(self, prompt="", resume="", fork=False, model="", effort=""):
        out = self.program()
        if resume:
            out += ["--resume", resume]
        return out + (["-m", model] if model else []) + (["-i", prompt] if prompt else [])

    def summarise(self, task, file, out, model="", effort=""):
        argv = self.program() + (["-m", model] if model else [])
        return argv + ["--approval-mode", "plan", "-p", task], file.read_text(errors="replace")

    # ------------------------------------------------------------ models

    def models(self):
        found = []
        try:
            run = subprocess.run(self.program() + ["--list-models"], capture_output=True, text=True, timeout=40, cwd=str(self._anywhere()))
            for line in run.stdout.splitlines():
                m = re.match(r"\W*(auto\b|gemini-[\w.-]+)", line.strip())
                if m and m.group(1) not in found:
                    found.append(m.group(1))
        except (OSError, subprocess.SubprocessError):
            pass
        return [model(f, "Auto" if f == "auto" else self.model_name(f), "Picks a model for each request" if f == "auto" else "", window=WINDOW)
                for f in found or ["auto"]]

    def _anywhere(self):
        desktop = transcript.home() / "Desktop"
        return desktop if desktop.is_dir() else transcript.home()

    def default(self):
        chosen = (read_json(transcript.home() / ".gemini/settings.json") or {}).get("model")
        chosen = chosen.get("name") if isinstance(chosen, dict) else chosen
        return dict(model=chosen if isinstance(chosen, str) else "", effort="")

    def model_name(self, ident):
        return re.sub(r"\b[a-z]", lambda m: m.group().upper(), (ident or "").replace("-", " "))

    def window(self, ident):
        return WINDOW if ident else 0

    # ------------------------------------------------------------ sessions

    def _folders(self):
        """project name -> folder on disk"""
        listed = (read_json(transcript.home() / ".gemini/projects.json") or {}).get("projects")
        out = {name: cwd for cwd, name in listed.items() if isinstance(name, str)} if isinstance(listed, dict) else {}
        for mark in (transcript.home() / ".gemini/tmp").glob("*/.project_root"):
            try:
                out.setdefault(mark.parent.name, mark.read_text().strip())
            except OSError:
                pass
        return out

    def _chats(self, project="*"):
        for kind in ("json", "jsonl"):
            yield from (transcript.home() / ".gemini/tmp").glob(project + "/chats/session-*." + kind)

    @staticmethod
    def _chat(path):
        """One chat as dict(sessionId, startTime, messages), from either format the CLI has used."""
        if path.suffix == ".json":
            chat = read_json(path)
            return chat if isinstance(chat, dict) else {}
        about, messages, order = {}, {}, []
        for d in transcript.tail_lines(path):
            if d.get("sessionId") and "type" not in d:
                about.update(d)
            elif d.get("type") and d.get("id"):   # a later record with the same id replaces it
                if d["id"] not in messages:
                    order.append(d["id"])
                messages[d["id"]] = d
        return dict(about, messages=[messages[i] for i in order])

    def locate(self, row):
        cwd = row.get("cwd") or ""
        since = transcript.started_at(row) - 5
        for project, folder in self._folders().items():
            if folder != cwd:
                continue
            chats = [f for f in self._chats(project) if mtime(f) >= since]
            if chats:
                path = max(chats, key=mtime)
                return Ref(self.id, self._chat(path).get("sessionId") or "", path, cwd)
            logs = transcript.home() / ".gemini/tmp" / project / "logs.json"
            if logs.is_file():
                return Ref(self.id, "", logs, cwd, since=since, partial=True)
        return Ref(self.id, cwd=cwd)

    def find(self, session):
        if not SESSION_ID.match(session or ""):
            return None
        for path in sorted(self._chats(), key=mtime, reverse=True):
            # the file name ends in the first part of the id
            if session[:8] in path.name:
                chat = self._chat(path)
                if chat.get("sessionId") == session:
                    return Ref(self.id, session, path, self._folders().get(path.parent.parent.name, ""))
        return None

    def past(self):
        out, folders = [], self._folders()
        for path in self._chats():
            try:
                entry = self._past.get(path, lambda: self._read_past(path))
            except OSError:
                continue
            if entry:
                entry.cwd = folders.get(path.parent.parent.name, "")
                out.append(entry)
        return out

    def _read_past(self, path):
        chat = self._chat(path)
        prompts = [p for p in (clean_prompt(joined(m.get("content"))) for m in chat.get("messages") or [] if m.get("type") == "user") if p]
        if not prompts or not chat.get("sessionId") or chat.get("kind") == "subagent":
            return None
        stat, use = path.stat(), self._use(chat)
        return Past(self.id, chat["sessionId"], "", one_line(chat.get("summary") or prompts[0], 120), one_line(prompts[-1], 240), path=path,
                    created=iso(chat.get("startTime")) or 0, updated=stat.st_mtime, size=stat.st_size,
                    model=use["model"], used=use["used"], window=use["window"])

    # ------------------------------------------------------------ what was said

    def log(self, ref):
        log = Log()
        if not ref.path:
            return log, []
        if ref.partial:
            entries = read_json(ref.path)
            for e in entries if isinstance(entries, list) else []:
                if isinstance(e, dict) and e.get("type") == "user" and (iso(e.get("timestamp")) or 0) >= ref.since:
                    log.add("user", clean_prompt(e.get("message", "")), iso(e.get("timestamp")))
            return log, []
        for m in self._chat(ref.path).get("messages") or []:
            at, words = iso(m.get("timestamp")), joined(m.get("content"))
            if m.get("type") == "user":
                log.add("user", clean_prompt(words), at)
            elif m.get("type") == "gemini":
                log.add("agent", words, at)
                for call in m.get("toolCalls") or []:
                    log.add("tool", tool_line(call.get("displayName") or call.get("name", "tool"), call.get("args") or {}), at)
            elif m.get("type") in ("error", "info"):
                if not log.note_limit(words, at) and m.get("type") == "error":
                    log.add("note", words, at, kind="error")
        return log, []

    # ------------------------------------------------------------ context

    def usage(self, ref):
        return self._use(self._chat(ref.path)) if ref.path and not ref.partial else {}

    def _use(self, chat):
        for m in reversed(chat.get("messages") or []):
            if m.get("type") == "gemini" and isinstance(m.get("tokens"), dict):
                tokens = m["tokens"]
                used = tokens.get("total") or (tokens.get("input") or 0) + (tokens.get("output") or 0)
                return dict(used=used, window=WINDOW, model=m.get("model") or "", effort="")
        return dict(used=0, window=0, model="", effort="")
