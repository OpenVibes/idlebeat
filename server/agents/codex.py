"""Codex.

  ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl   every conversation (a running one has its file open)
  ~/.codex/session_index.jsonl                   their names
  ~/.codex/models_cache.json                     the models this account may use, with their effort levels
"""
import re
from pathlib import Path

import transcript
from agents.base import Agent, Past, Ref, SESSION_ID, flag, model, read_json
from transcript import Log, clean_prompt, clip, iso, joined, one_line, tool_line


class Codex(Agent):
    id = command = "codex"
    name, short, vendor, color = "Codex", "Codex", "OpenAI", "#5fd4c4"
    markers = ("@openai/codex/",)
    headless_commands = frozenset({"exec", "e"})
    value_flags = frozenset({"-c", "--config", "-m", "--model", "-s", "--sandbox", "-a", "--ask-for-approval", "-p", "--profile", "-C", "--cd",
                             "-i", "--image", "--enable", "--disable", "--add-dir"})
    not_sessions = frozenset({"app-server", "mcp-server", "login", "completion"})
    efforts = ("low", "medium", "high", "xhigh")
    can_resume = can_fork = can_summarise = True
    compact_command = "/compact"

    def __init__(self):
        self._usage, self._past, self._prompts, self._told = transcript.ByFile(), transcript.ByFile(), transcript.ByFile(), transcript.ByFile()

    def argv(self, prompt="", resume="", fork=False, model="", effort=""):
        # Its "update available" menu would swallow the first message, with Update as the answer to Enter.
        out = self.program() + ["-c", "check_for_update_on_startup=false"]
        if resume:
            out += ["fork" if fork else "resume", resume]
        out += self._options(model, effort)
        return out + (flag(prompt) if prompt else [])

    def _options(self, model, effort):
        return (["-m", model] if model else []) + (["-c", 'model_reasoning_effort="%s"' % effort] if effort else [])

    def summarise(self, task, file, out, model="", effort=""):
        argv = self.program() + ["exec", "--skip-git-repo-check", "--sandbox", "read-only", "--output-last-message", str(out)]
        return argv + self._options(model, effort) + ["-"], task + "\n\n" + file.read_text(errors="replace")

    # ------------------------------------------------------------ models

    def _known(self):
        found = (read_json(transcript.home() / ".codex/models_cache.json") or {}).get("models")
        return [m for m in found if isinstance(m, dict) and m.get("slug")] if isinstance(found, list) else []

    def models(self):
        out = []
        for m in sorted(self._known(), key=lambda m: m.get("priority") or 0):
            if m.get("visibility") not in (None, "list"):
                continue
            levels = [l.get("effort") if isinstance(l, dict) else l for l in m.get("supported_reasoning_levels") or []]
            out.append(model(m["slug"], m.get("display_name") or m["slug"], one_line(m.get("description"), 120),
                             [l for l in levels if isinstance(l, str)], m.get("default_reasoning_level") or "",
                             self.window(m["slug"])))
        return out

    def default(self):
        settings = {}
        try:
            for line in (transcript.home() / ".codex/config.toml").read_text().splitlines():
                if line.lstrip().startswith("["):
                    break   # only the top-level keys
                m = re.match(r'\s*(model|model_reasoning_effort)\s*=\s*"([^"]+)"', line)
                if m:
                    settings[m.group(1)] = m.group(2)
        except OSError:
            pass
        return dict(model=settings.get("model", ""), effort=settings.get("model_reasoning_effort", ""))

    def model_name(self, ident):
        return next((m.get("display_name") for m in self._known() if m["slug"] == ident and m.get("display_name")), ident)

    def window(self, ident):
        m = next((m for m in self._known() if m["slug"] == ident), {})
        size = m.get("context_window") or 0
        return int(size * (m.get("effective_context_window_percent") or 100) / 100)

    # ------------------------------------------------------------ sessions

    def files(self):
        for folder in ("sessions/*/*/*", "archived_sessions"):
            yield from (transcript.home() / ".codex").glob(folder + "/rollout-*.jsonl")

    def locate(self, row):
        path = None
        for f in transcript.open_files(row["pid"]):
            if "/.codex/sessions/" in f and Path(f).name.startswith("rollout-") and f.endswith(".jsonl"):
                path = Path(f)
                break
        if not path:
            path = self._newest(row)
        if not path:
            return Ref(self.id, cwd=row.get("cwd") or "")
        meta = self._meta(path)
        return Ref(self.id, meta.get("id") or "", path, row.get("cwd") or meta.get("cwd") or "", self._title(meta.get("id")))

    def _newest(self, row):
        since = transcript.started_at(row) - 5
        candidates = []
        for day in sorted((transcript.home() / ".codex/sessions").glob("*/*/*"))[-3:]:
            for f in day.glob("rollout-*.jsonl"):
                try:
                    if f.stat().st_mtime >= since:
                        candidates.append((f.stat().st_mtime, f))
                except OSError:
                    continue
        for _, f in sorted(candidates, reverse=True):
            if self._meta(f).get("cwd") == row.get("cwd"):
                return f
        return None

    def _meta(self, path):
        for d in transcript.head_lines(path):
            if d.get("type") == "session_meta":
                meta = d.get("payload") or {}
                return dict(meta, id=meta.get("id") or meta.get("session_id") or "")
            break
        return {}

    def _titles(self):
        out = {}
        try:
            for d in transcript.tail_lines(transcript.home() / ".codex/session_index.jsonl", 2 << 20):
                if d.get("id") and d.get("thread_name"):
                    out[d["id"]] = d["thread_name"]
        except OSError:
            pass
        return out

    def _title(self, session):
        return self._titles().get(session, "") if session else ""

    def find(self, session):
        if not SESSION_ID.match(session or ""):
            return None
        for path in self.files():
            if session in path.name:
                meta = self._meta(path)
                if meta.get("id") == session:
                    return Ref(self.id, session, path, meta.get("cwd") or "", self._title(session))
        return None

    def past(self):
        out, titles = [], self._titles()
        for path in self.files():
            try:
                entry = self._past.get(path, lambda: self._read_past(path))
            except OSError:
                continue
            if entry:
                entry.title = one_line(titles.get(entry.session) or entry.title, 120)
                out.append(entry)
        return out

    def _read_past(self, path):
        meta = self._meta(path)
        if not meta.get("id"):
            return None
        stat = path.stat()
        e = Past(self.id, meta["id"], meta.get("cwd") or "", size=stat.st_size, updated=stat.st_mtime, path=path,
                 created=iso(meta.get("timestamp")) or 0,
                 headless=meta.get("originator") == "codex_exec" or meta.get("source") == "exec")
        e.prompt = one_line(self._last_prompt(path), 240)
        if not e.prompt:
            return None
        for d in transcript.head_lines(path, 2 << 20):
            text = self._user(d)
            if text:
                e.title = one_line(text, 120)
                break
        use = self._read_usage(path)
        e.model, e.effort, e.used, e.window = use["model"], use["effort"], use["used"], use["window"]
        return e

    # ------------------------------------------------------------ what was said

    def _user(self, d):
        p = d.get("payload") or {}
        if d.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "user":
            return clean_prompt(joined(p.get("content")))
        return ""

    def log(self, ref):
        log = Log()
        for d in transcript.tail_lines(ref.path) if ref.path else []:
            kind, p, at = d.get("type"), d.get("payload") or {}, iso(d.get("timestamp"))
            if kind == "response_item":
                t = p.get("type")
                if t == "message" and p.get("role") == "user":
                    log.add("user", self._user(d), at)
                elif t == "message" and p.get("role") == "assistant":
                    log.add("agent", joined(p.get("content")), at)
                elif t in ("function_call", "custom_tool_call", "local_shell_call"):
                    args = p.get("arguments") if t == "function_call" else p.get("input") if t == "custom_tool_call" else p.get("action")
                    log.add("tool", tool_line(p.get("name") or "shell", args), at, tool=p.get("name") or "shell")
            elif kind == "compacted":
                log.add("note", "Conversation compacted", at, kind="compact", summary=clip(str(p.get("message") or ""), 24000))
            elif kind == "event_msg" and p.get("type") in ("error", "stream_error"):
                text = p.get("message") or ""
                if not log.note_limit(text, at):
                    log.add("note", text, at, kind="error")
            elif kind == "event_msg" and p.get("type") == "turn_aborted":
                log.add("note", "Interrupted", at)
        return log, []

    def last_prompt(self, ref):
        return self._prompts.get(ref.path, lambda: self._last_prompt(ref.path)) if ref.path else ""

    def _last_prompt(self, path):
        for d in transcript.reverse_records(path):
            text = self._user(d)
            if text:
                return clip(text, 240)
        return ""

    # ------------------------------------------------------------ context

    def usage(self, ref):
        return self._usage.get(ref.path, lambda: self._read_usage(ref.path)) if ref.path else {}

    def limits(self):
        """Codex writes the limits it was told about into its sessions: the newest one that has them."""
        try:
            recent = sorted(self.files(), key=lambda f: f.stat().st_mtime, reverse=True)[:4]
        except OSError:
            return None
        for path in recent:
            found = self._told.get(path, lambda: self._read_limits(path))
            if found:
                return found
        return None

    def _read_limits(self, path):
        for d in transcript.reverse_records(path, 1 << 20):
            told = (d.get("payload") or {}).get("rate_limits") if isinstance(d.get("payload"), dict) else None
            if not isinstance(told, dict):
                continue
            windows = []
            for key in ("primary", "secondary"):
                w = told.get(key)
                if isinstance(w, dict) and isinstance(w.get("used_percent"), (int, float)):
                    minutes = int(w.get("window_minutes") or 0)
                    title = {300: "5 hours", 1440: "Day", 10080: "Week"}.get(minutes) or ("%d hours" % (minutes // 60) if minutes >= 60 else "Limit")
                    windows.append(dict(title=title, minutes=minutes, used=w["used_percent"], resets_at=w.get("resets_at") or 0))
            if windows:
                return dict(account="", plan=str(told.get("plan_type") or "").capitalize(), at=iso(d.get("timestamp")) or 0, windows=windows)
        return None

    def _read_usage(self, path):
        out = dict(used=0, window=0, model="", effort="")
        counted = False
        for d in transcript.reverse_records(path, 8 << 20):
            kind, p = d.get("type"), d.get("payload") or {}
            if kind == "event_msg" and p.get("type") == "token_count" and not counted:
                info = p.get("info") or {}
                last = info.get("last_token_usage") or {}
                if last:
                    out["used"], out["window"], counted = last.get("total_tokens") or 0, info.get("model_context_window") or 0, True
            elif kind == "turn_context" and not out["model"]:
                out["model"] = p.get("model") or ""
                effort = p.get("effort") or (p.get("collaboration_mode") or {}).get("settings", {}).get("reasoning_effort")
                out["effort"] = effort if isinstance(effort, str) else ""
            if counted and out["model"]:
                break
        if not out["effort"] and out["model"]:   # it only says so when it isn't the default
            known = next((m for m in self._known() if m["slug"] == out["model"]), {})
            out["effort"] = known.get("default_reasoning_level") or ""
        out["window"] = out["window"] or self.window(out["model"])
        return out
