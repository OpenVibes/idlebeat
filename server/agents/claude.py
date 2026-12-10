"""Claude Code.

  ~/.claude/sessions/<pid>.json               the running sessions: id, busy / idle / waiting
  ~/.claude/projects/<folder>/<id>.jsonl      every conversation, one record per line
  ~/.claude/projects/<folder>/<id>/subagents/ its subagents' transcripts
"""
import re
import sys
import time

import transcript
from agents.base import Agent, Past, Ref, SESSION_ID, flag, model, read_json
from transcript import Log, clean_prompt, clip, iso, joined, one_line, tool_line

QUIET = 30 * 60   # a subagent with no word for this long, never marked finished, was cut off


class Claude(Agent):
    id = command = "claude"
    name, short, vendor, color = "Claude Code", "Claude", "Anthropic", "#f08a5d"
    markers = ("@anthropic-ai/claude-code/",)
    headless_flags = frozenset({"-p", "--print"})
    efforts = ("low", "medium", "high", "xhigh", "max")
    can_resume = can_fork = can_summarise = compact_notes = True
    compact_command = "/compact"

    def __init__(self):
        self._prompts, self._usage, self._past = transcript.ByFile(), transcript.ByFile(), transcript.ByFile()

    def owns(self, executable, argv):
        name = executable.rsplit("/", 1)[-1].lower()
        if "/claude/versions/" in executable and re.fullmatch(r"[\d.]+", name):
            return True
        return super().owns(executable, argv)

    def argv(self, prompt="", resume="", fork=False, model="", effort=""):
        out = self.program()
        if resume:
            out += ["--resume", resume] + (["--fork-session"] if fork else [])
        if model:
            out += ["--model", model]
        if effort:
            out += ["--effort", effort]
        return out + (flag(prompt) if prompt else [])

    def summarise(self, task, file, out, model="", effort=""):
        # No tools, no MCP servers, nothing saved: it only reads what it is given and writes text.
        argv = self.program() + ["-p", "--output-format", "text", "--no-session-persistence", "--strict-mcp-config"]
        argv += ["--model", model] if model else []
        argv += ["--effort", effort] if effort else []
        return argv + ["--tools", ""], task + "\n\n" + file.read_text(errors="replace")

    # ------------------------------------------------------------ models

    def models(self):
        found = [model("opus", "Opus", "The newest Opus"), model("sonnet", "Sonnet", "The newest Sonnet"),
                 model("haiku", "Haiku", "The newest Haiku, quickest")]
        extra = (read_json(transcript.home() / ".claude.json") or {}).get("additionalModelOptionsCache")
        for o in extra if isinstance(extra, list) else []:   # what /model offers this account on top
            if isinstance(o, dict) and isinstance(o.get("value"), str) and o["value"] not in [m["id"] for m in found]:
                found.append(model(o["value"], str(o.get("label") or o["value"]), str(o.get("description") or "")))
        for m in found:
            m["efforts"], m["window"] = list(self.efforts), 0
        return found

    def default(self):
        settings = read_json(transcript.home() / ".claude/settings.json") or {}
        chosen = settings.get("model") if isinstance(settings.get("model"), str) else ""
        effort = settings.get("effortLevel")
        for name, about in (settings.get("modelSettings") or {}).items() if isinstance(settings.get("modelSettings"), dict) else []:
            if isinstance(about, dict) and (chosen or "opus") in name:   # the effort it remembers for that model
                effort = about.get("effortLevel") or effort
        return dict(model=chosen, effort=effort if isinstance(effort, str) else "")

    def model_name(self, ident):
        """claude-opus-5-5[1m] -> Opus 5.5"""
        m = re.match(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?![\d])", ident or "")
        if m:
            return m.group(1).capitalize() + " " + m.group(2) + ("." + m.group(3) if m.group(3) else "")
        return {"opus": "Opus", "sonnet": "Sonnet", "haiku": "Haiku"}.get(ident, ident)

    def window(self, ident, used=0):
        m = re.match(r"claude-[a-z]+-(\d+)", ident or "")
        big = "[1m]" in (ident or "") or (m and int(m.group(1)) >= 5) or used > 200000
        return 1000000 if big else 200000

    # ------------------------------------------------------------ sessions

    def state(self, row):
        """~/.claude/sessions/<pid>.json of this process: session id, status, name."""
        folder = transcript.home() / ".claude/sessions"
        start = transcript.proc_start(row["pid"]) if sys.platform.startswith("linux") else None
        try:
            files = list(folder.glob("*.json"))
        except OSError:
            return None
        for f in files:
            s = read_json(f)
            if not isinstance(s, dict) or not s.get("sessionId"):
                continue
            if start and s.get("procStart") == start:
                return s
            if not start and s.get("pid") == row["pid"]:
                return s
        return None

    def status(self, row):
        return (self.state(row) or {}).get("status") or None

    def status_stamp(self, row):
        return (self.state(row) or {}).get("statusUpdatedAt")

    def projects(self):
        return transcript.home() / ".claude/projects"

    def find(self, session):
        if not SESSION_ID.match(session or ""):
            return None
        path = next(self.projects().glob("*/" + session + ".jsonl"), None)
        if not path:
            return None
        past = self._past.get(path, lambda: self._read_past(path))
        return Ref(self.id, session, path, past.cwd if past else "", past.title if past else "")

    def locate(self, row):
        state = self.state(row)
        ref = Ref(self.id, cwd=row.get("cwd") or "", status=(state or {}).get("status", ""), title=(state or {}).get("name", ""))
        if state:
            ref.session = state["sessionId"]
            ref.path = next(self.projects().glob("*/" + state["sessionId"] + ".jsonl"), None)
            if ref.path:
                try:
                    past = self._past.get(ref.path, lambda: self._read_past(ref.path))
                    ref.title = past.title if past and past.title else ref.title   # its own name is only the folder's and two letters
                except OSError:
                    pass
                return ref
        # Older Claude Code, or no state file: the newest transcript of this folder written since the process started.
        folder = self.projects() / re.sub(r"[^A-Za-z0-9]", "-", row.get("cwd") or "")
        try:
            files = [f for f in folder.glob("*.jsonl") if f.stat().st_mtime >= transcript.started_at(row) - 5]
        except OSError:
            files = []
        if files and not state:
            ref.path = max(files, key=lambda f: f.stat().st_mtime)
            ref.session = ref.path.stem
        return ref

    def past(self):
        out = []
        for path in self.projects().glob("*/*.jsonl"):
            if path.name.startswith("agent-"):
                continue
            try:
                entry = self._past.get(path, lambda: self._read_past(path))
            except OSError:
                continue
            if entry:
                out.append(entry)
        return out

    def _read_past(self, path):
        """The head and the tail of a transcript say all the history list needs."""
        stat = path.stat()
        e = Past(self.id, path.stem, size=stat.st_size, updated=stat.st_mtime, path=path)
        first = ""
        for d in transcript.head_lines(path):
            e.cwd = e.cwd or d.get("cwd") or ""
            e.created = e.created or iso(d.get("timestamp")) or 0
            if d.get("entrypoint"):
                e.headless = str(d["entrypoint"]).startswith("sdk")
            if not first and d.get("type") == "user" and not (d.get("isMeta") or d.get("isSidechain") or d.get("isCompactSummary")):
                first = clean_prompt(joined((d.get("message") or {}).get("content")))
            if first and e.cwd:
                break
        newest, ai_title = "", ""
        for d in transcript.reverse_records(path, 3 << 20):
            kind = d.get("type")
            if kind == "ai-title" and not ai_title:
                ai_title = d.get("aiTitle") or ""
            elif kind == "last-prompt" and not newest:
                newest = clean_prompt(d.get("lastPrompt") or "")
            elif kind in ("custom-title", "summary") and not e.title:
                e.title = d.get("customTitle") or d.get("summary") or ""
            if newest and ai_title:
                break
        if not first and not newest:
            return None   # opened and closed without a word
        e.title = one_line(e.title or ai_title or first or newest, 120)
        e.prompt = one_line(newest or first, 240)
        use = self._read_usage(path)
        e.model, e.effort, e.used, e.window = use["model"], use["effort"], use["used"], use["window"]
        return e

    # ------------------------------------------------------------ what was said

    def log(self, ref):
        if not ref.path:
            return Log(), []
        log, subs = self._messages(ref.path)
        return log, self._subagents(ref.path, subs)

    def subagent_log(self, ref, ident):
        target = ref.path.with_suffix("") / "subagents" / ("agent-" + ident + ".jsonl") if ref.path else None
        if not target or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", ident) or not target.is_file():
            raise KeyError("Unknown subagent")
        return self._messages(target, sidechain=True)[0]

    def _messages(self, path, sidechain=False):
        log, subagents = Log(), {}
        for d in transcript.tail_lines(path):
            kind, at = d.get("type"), iso(d.get("timestamp"))
            if d.get("isSidechain") and not sidechain:
                continue
            message = d.get("message") or {}
            content = message.get("content")
            if kind == "user":
                if d.get("isCompactSummary"):
                    log.add("note", "Conversation compacted", at, kind="compact", summary=clip(joined(content), 24000))
                    continue
                if d.get("isMeta"):
                    continue
                blocks = [{"type": "text", "text": content}] if isinstance(content, str) else (content or [])
                for b in blocks:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text":
                        text = b.get("text", "")
                        if text.startswith("[Request interrupted by user"):
                            log.add("note", "Interrupted", at)
                            continue
                        prompt = clean_prompt(text)
                        if prompt:
                            log.add("user", prompt, at)
                    elif b.get("type") == "tool_result" and b.get("tool_use_id") in subagents:
                        sub = subagents[b["tool_use_id"]]
                        result = d.get("toolUseResult") if isinstance(d.get("toolUseResult"), dict) else {}
                        if result.get("agentId"):
                            sub["id"] = result["agentId"]
                        if result.get("status") not in (None, "async_launched"):
                            sub["status"] = "done"
                        elif not result.get("isAsync"):
                            sub["status"] = "done"
            elif kind == "attachment" and (d.get("attachment") or {}).get("type") == "queued_command":
                prompt = clean_prompt(joined(d["attachment"].get("prompt")))
                if prompt:
                    log.add("user", prompt, at, queued=True)
            elif kind == "assistant":
                for b in content if isinstance(content, list) else []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text":
                        text = b.get("text", "")
                        if d.get("isApiErrorMessage") or message.get("model") == "<synthetic>":
                            if not log.note_limit(text, at):
                                log.add("note", text, at, kind="error")
                        else:
                            log.add("agent", text, at)
                    elif b.get("type") == "tool_use":
                        name, args = b.get("name", "tool"), b.get("input") or {}
                        if name in ("Task", "Agent"):
                            sub = dict(tool=b.get("id"), id="", description=args.get("description", "Subagent"),
                                       type=args.get("subagent_type", "general-purpose"), prompt=clip(args.get("prompt", ""), 600),
                                       status="running", at=at, background=bool(args.get("run_in_background")))
                            subagents[b.get("id")] = sub
                            log.add("tool", "Subagent: " + sub["description"], at, tool=name, subagent=b.get("id"))
                        else:
                            log.add("tool", tool_line(name, args), at, tool=name)
            elif kind == "system":
                text = d.get("content") or (d.get("error") or {}).get("formatted") or ""
                if d.get("subtype") in ("api_error", "informational") and isinstance(text, str):
                    if not log.note_limit(text, at) and d.get("subtype") == "api_error":
                        log.add("note", text, at, kind="error")
        return log, subagents

    def _subagents(self, path, from_transcript):
        """Subagents from <session>/subagents/*.meta.json, joined with what the main transcript says about them."""
        folder = path.with_suffix("") / "subagents"
        by_tool = {s["tool"]: s for s in from_transcript.values()}
        result = {}
        try:
            metas = sorted(folder.glob("*.meta.json"))
        except OSError:
            metas = []
        for meta_file in metas:
            meta = read_json(meta_file)
            if not isinstance(meta, dict):
                continue
            agent_id = meta_file.name[len("agent-"):-len(".meta.json")] if meta_file.name.startswith("agent-") else meta_file.stem
            base = by_tool.pop(meta.get("toolUseId"), {}) if meta.get("toolUseId") else {}
            try:
                stat = (folder / ("agent-" + agent_id + ".jsonl")).stat()
                last, size = stat.st_mtime, stat.st_size
            except OSError:
                last, size = None, 0
            status = "done" if meta.get("finished") else "running"
            if status == "running" and last and time.time() - last > QUIET:
                status = "stalled"
            result[agent_id] = dict(id=agent_id, description=meta.get("description") or base.get("description") or "Subagent",
                                    type=meta.get("agentType") or base.get("type") or "", model=meta.get("model", ""),
                                    status=status, background=meta.get("requestShape") == "background" or base.get("background", False),
                                    prompt=base.get("prompt", ""), at=base.get("at"), last=last, size=size)
        for s in by_tool.values():   # mentioned in the transcript but no file (older versions)
            key = s.get("id") or s["tool"]
            result.setdefault(key, dict(id=key, description=s["description"], type=s["type"], model="", status=s["status"],
                                        background=s["background"], prompt=s["prompt"], at=s["at"], last=None, size=0))
        return sorted(result.values(), key=lambda s: s.get("at") or s.get("last") or 0)

    def running_subagents(self, ref):
        count = 0
        folder = ref.path.with_suffix("") / "subagents" if ref.path else None
        for meta_file in folder.glob("*.meta.json") if folder else []:
            meta = read_json(meta_file) or {}
            work = meta_file.with_name(meta_file.name.replace(".meta.json", ".jsonl"))
            if not meta.get("finished") and work.exists() and time.time() - work.stat().st_mtime < QUIET:
                count += 1
        return count

    def last_prompt(self, ref):
        return self._prompts.get(ref.path, lambda: self._last_prompt(ref.path)) if ref.path else ""

    def _last_prompt(self, path):
        fallback = ""
        for d in transcript.reverse_records(path):
            kind = d.get("type")
            if kind == "last-prompt" and d.get("lastPrompt") and not fallback:
                fallback = d["lastPrompt"]   # can lag behind prompts queued while the agent was busy
                continue
            if kind == "attachment" and (d.get("attachment") or {}).get("type") == "queued_command":
                text = joined(d["attachment"].get("prompt"))
            elif kind == "user" and not (d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary")):
                text = joined((d.get("message") or {}).get("content"))
            else:
                continue
            text = clean_prompt(text)
            if text and not text.startswith("[Request interrupted"):
                return clip(text, 240)
        return clip(clean_prompt(fallback), 240)

    # ------------------------------------------------------------ context

    def usage(self, ref):
        return self._usage.get(ref.path, lambda: self._read_usage(ref.path)) if ref.path else {}

    def _read_usage(self, path):
        """The newest reply says how much it was given; the newest request says with which effort."""
        out = dict(used=0, window=0, model="", effort="")
        compacted = False
        for d in transcript.reverse_records(path, 8 << 20):
            kind = d.get("type")
            if kind == "system" and d.get("subtype") == "compact_boundary" and not out["model"]:
                after = (d.get("compactMetadata") or {}).get("postTokens")
                out["used"], compacted = after if isinstance(after, int) else 0, True
            elif kind == "api-request" and not out["effort"]:
                params = d.get("params") if isinstance(d.get("params"), dict) else {}
                effort = (params.get("output_config") or {}).get("effort")
                out["effort"] = effort if isinstance(effort, str) else ""
            elif kind == "assistant" and not d.get("isSidechain") and not out["model"]:
                message = d.get("message") or {}
                use = message.get("usage") or {}
                total = sum(use.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))
                if message.get("model") in (None, "<synthetic>") or not total:
                    continue
                out["model"] = message["model"]
                if not compacted:
                    out["used"] = total
            if out["model"] and out["effort"]:
                break
        if out["model"]:
            out["window"] = self.window(out["model"], out["used"])
        return out
