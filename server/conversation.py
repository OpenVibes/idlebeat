"""What a session said: the user's prompts, the agent's replies and tool calls, and its subagents.

Read-only, from the files each CLI keeps in the home folder:
  Claude Code  ~/.claude/sessions/<pid>.json -> ~/.claude/projects/<folder>/<session>.jsonl (+ <session>/subagents/)
  Codex        the rollout file the process has open, ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl
  Gemini CLI   ~/.gemini/tmp/<project>/chats/session-*.json, else logs.json (prompts only)
  agy          ~/.gemini/antigravity-cli/history.jsonl (prompts only: replies are kept in a binary store)
Only the dashboard's operators see any of it (see manager.py).
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

NAMES = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI", "agy": "Antigravity (agy)"}
LIMIT = re.compile(r"usage limit|limit reached|hit your (usage |rate )?limit|rate.?limit|quota (exceeded|exhausted)|"
                   r"out of (credits|usage)|resets? (at|in) \d|insufficient_quota|RESOURCE_EXHAUSTED", re.I)
TAIL = 24 << 20          # parse at most the last 24 MB of a transcript
MAX_TEXT = 6000          # characters kept per message
MAX_MESSAGES = 400       # messages returned per request (the newest)
SKIP_PROMPT = ("<task-notification>", "<local-command-stdout>", "<local-command-stderr>", "<system-reminder>",
               "<command-message>", "<environment_context>", "<user_instructions>", "<permissions", "# AGENTS.md",
               "<turn_aborted>", "Caveat: The messages below were generated")


def home():
    return Path.home()


# ---------------------------------------------------------------- processes

def proc_start(pid):
    """The process start time in clock ticks since boot (Linux), the same inside and outside a pid namespace."""
    try:
        return (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def proc_started_at(row):
    return time.time() - (row.get("age") or 0)


def open_files(pid):
    if sys.platform.startswith("linux"):
        out = []
        fd = Path("/proc") / str(pid) / "fd"
        try:
            for f in fd.iterdir():
                try:
                    out.append(os.readlink(f))
                except OSError:
                    pass
        except OSError:
            pass
        return out
    try:
        listing = subprocess.run(["/usr/sbin/lsof", "-p", str(pid), "-Fn"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line[1:] for line in listing.splitlines() if line.startswith("n")]


# ---------------------------------------------------------------- text helpers

def clip(text, n=MAX_TEXT):
    text = text.strip()
    return text if len(text) <= n else text[:n].rstrip() + " …"


def clean_prompt(text):
    """A user turn as the person typed it, or '' for turns the CLI wrote itself."""
    text = re.sub(r"<(system-reminder|ide_opened_file|ide_selection|ide_diagnostics)>.*?</\1>", "", text or "", flags=re.S).strip()
    command = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
    if command:
        args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
        return (command.group(1).strip() + " " + (args.group(1).strip() if args else "")).strip()
    if not text or text.startswith(SKIP_PROMPT):
        return ""
    return text


def tool_line(name, args):
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            first = args.strip().splitlines()[0] if args.strip() else ""
            return name + (": " + clip(first, 180) if first else "")
    if isinstance(args, dict):
        for key in ("command", "cmd", "file_path", "path", "absolute_path", "notebook_path", "pattern", "url", "query",
                    "description", "skill", "prompt"):
            value = args.get(key)
            if isinstance(value, list):
                value = " ".join(map(str, value))
            if value:
                return name + ": " + clip(str(value).splitlines()[0] if str(value).strip() else str(value), 180)
    return name


def tail_lines(path, limit=TAIL):
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - limit))
        data = f.read()
    lines = data.split(b"\n")
    if size > limit:
        lines = lines[1:]   # the first one is cut
    for raw in lines:
        if raw.strip():
            try:
                yield json.loads(raw)
            except ValueError:
                continue


def reverse_records(path, limit=32 << 20, block=1 << 20):
    """JSON lines from the end of a file backwards, up to `limit` bytes: finding the newest prompt is cheap
    even when tool output (screenshots, logs) has made the transcript huge."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        pos, rest, read = f.tell(), b"", 0
        while pos > 0 and read < limit:
            step = min(block, pos)
            pos -= step
            f.seek(pos)
            chunk = f.read(step) + rest
            read += step
            lines = chunk.split(b"\n")
            rest = lines[0] if pos > 0 else b""
            for raw in reversed(lines[1:] if pos > 0 else lines):
                if raw.strip():
                    try:
                        yield json.loads(raw)
                    except ValueError:
                        continue


_prompt_cache = {}


def iso(ts):
    """'2026-12-09T10:00:00.000Z' or epoch ms -> epoch seconds (float), else None."""
    if isinstance(ts, (int, float)):
        return ts / 1000 if ts > 1e11 else float(ts)
    if isinstance(ts, str):
        try:
            from datetime import datetime
            return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


class Log:
    """Messages in order, merging consecutive replies of the agent."""

    def __init__(self):
        self.items = []
        self.limit = ""

    def add(self, role, text, at=None, **extra):
        text = clip(text) if role != "tool" else text
        if not text:
            return
        last = self.items[-1] if self.items else None
        if role == "agent" and last and last["role"] == "agent" and not extra:
            last["text"] = clip(last["text"] + "\n\n" + text)
            return
        item = dict(role=role, text=text, at=at)
        item.update(extra)
        self.items.append(item)

    def note_limit(self, text, at=None):
        if text and LIMIT.search(text):
            self.limit = clip(text, 300)
            self.add("note", self.limit, at, kind="limit")
            return True
        return False


# ---------------------------------------------------------------- Claude Code

def claude_state(row):
    """~/.claude/sessions/<pid>.json of this process: session id, status, name."""
    folder = home() / ".claude/sessions"
    start = proc_start(row["pid"]) if sys.platform.startswith("linux") else None
    try:
        files = list(folder.glob("*.json"))
    except OSError:
        return None
    for f in files:
        try:
            s = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(s, dict) or not s.get("sessionId"):
            continue
        if start and s.get("procStart") == start:
            return s
        if not start and s.get("pid") == row["pid"]:
            return s
    return None


def project_slug(cwd):
    return re.sub(r"[^A-Za-z0-9]", "-", cwd or "")


def claude_file(row):
    state = claude_state(row)
    projects = home() / ".claude/projects"
    if state:
        for f in projects.glob("*/" + state["sessionId"] + ".jsonl"):
            return f, state
    # Older Claude Code, or no state file: the newest transcript of this folder written since the process started.
    folder = projects / project_slug(row.get("cwd"))
    try:
        files = [f for f in folder.glob("*.jsonl") if f.stat().st_mtime >= proc_started_at(row) - 5]
    except OSError:
        files = []
    files.sort(key=lambda f: f.stat().st_mtime)
    return (files[-1], state) if files else (None, state)


def claude_messages(path, sidechain=False):
    log, subagents = Log(), {}
    for d in tail_lines(path):
        kind, at = d.get("type"), iso(d.get("timestamp"))
        if d.get("isSidechain") and not sidechain:
            continue
        message = d.get("message") or {}
        content = message.get("content")
        if kind == "user":
            if d.get("isMeta") or d.get("isCompactSummary"):
                if d.get("isCompactSummary"):
                    log.add("note", "Conversation compacted", at)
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
            blocks = d["attachment"].get("prompt")
            text = blocks if isinstance(blocks, str) else "\n".join(
                b.get("text", "") for b in blocks or [] if isinstance(b, dict) and b.get("type") == "text")
            prompt = clean_prompt(text)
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


def claude_subagents(path, from_transcript):
    """Subagents from <session>/subagents/*.meta.json, joined with what the main transcript says about them."""
    folder = path.with_suffix("") / "subagents"
    by_tool = {s["tool"]: s for s in from_transcript.values()}
    result = {}
    try:
        metas = sorted(folder.glob("*.meta.json"))
    except OSError:
        metas = []
    for meta_file in metas:
        try:
            meta = json.loads(meta_file.read_text())
        except (OSError, ValueError):
            continue
        agent_id = meta_file.name[len("agent-"):-len(".meta.json")] if meta_file.name.startswith("agent-") else meta_file.stem
        transcript = folder / ("agent-" + agent_id + ".jsonl")
        base = by_tool.pop(meta.get("toolUseId"), {}) if meta.get("toolUseId") else {}
        try:
            stat = transcript.stat()
            last, size = stat.st_mtime, stat.st_size
        except OSError:
            last, size = None, 0
        status = "done" if meta.get("finished") else "running"
        if status == "running" and last and time.time() - last > 30 * 60:
            status = "stalled"   # no word for 30 minutes and never marked finished (the session ended mid-run)
        result[agent_id] = dict(id=agent_id, description=meta.get("description") or base.get("description") or "Subagent",
                                type=meta.get("agentType") or base.get("type") or "", model=meta.get("model", ""),
                                status=status, background=meta.get("requestShape") == "background" or base.get("background", False),
                                prompt=base.get("prompt", ""), at=base.get("at"), last=last, size=size)
    for s in by_tool.values():   # mentioned in the transcript but no file (older versions)
        key = s.get("id") or s["tool"]
        result.setdefault(key, dict(id=key, description=s["description"], type=s["type"], model="", status=s["status"],
                                    background=s["background"], prompt=s["prompt"], at=s["at"], last=None, size=0))
    return sorted(result.values(), key=lambda s: s.get("at") or s.get("last") or 0)


# ---------------------------------------------------------------- Codex

def codex_file(row):
    for f in open_files(row["pid"]):
        if "/.codex/sessions/" in f and Path(f).name.startswith("rollout-") and f.endswith(".jsonl"):
            return Path(f)
    root = home() / ".codex/sessions"
    since = proc_started_at(row) - 5
    candidates = []
    try:
        for day in sorted(root.glob("*/*/*"))[-3:]:
            for f in day.glob("rollout-*.jsonl"):
                if f.stat().st_mtime >= since:
                    candidates.append(f)
    except OSError:
        pass
    for f in sorted(candidates, key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            with open(f) as fh:
                meta = json.loads(fh.readline()).get("payload", {})
        except (OSError, ValueError):
            continue
        if meta.get("cwd") == row.get("cwd"):
            return f
    return None


def codex_messages(path):
    log, session = Log(), ""
    for d in tail_lines(path):
        kind, p, at = d.get("type"), d.get("payload") or {}, iso(d.get("timestamp"))
        if kind == "session_meta":
            session = p.get("id") or p.get("session_id") or session
        elif kind == "response_item":
            t = p.get("type")
            if t == "message" and p.get("role") in ("user", "assistant"):
                text = "\n".join(c.get("text", "") for c in p.get("content") or [] if isinstance(c, dict))
                if p["role"] == "user":
                    prompt = clean_prompt(text)
                    if prompt:
                        log.add("user", prompt, at)
                else:
                    log.add("agent", text, at)
            elif t in ("function_call", "custom_tool_call", "local_shell_call"):
                args = p.get("arguments") if t == "function_call" else p.get("input") if t == "custom_tool_call" else p.get("action")
                log.add("tool", tool_line(p.get("name") or "shell", args), at, tool=p.get("name") or "shell")
        elif kind == "event_msg" and p.get("type") in ("error", "stream_error"):
            text = p.get("message") or ""
            if not log.note_limit(text, at):
                log.add("note", text, at, kind="error")
        elif kind == "event_msg" and p.get("type") == "turn_aborted":
            log.add("note", "Interrupted", at)
    return log, session


# ---------------------------------------------------------------- Gemini CLI and agy

def gemini_project(cwd):
    try:
        projects = json.loads((home() / ".gemini/projects.json").read_text()).get("projects", {})
    except (OSError, ValueError):
        projects = {}
    name = projects.get(cwd)
    return home() / ".gemini/tmp" / name if name else None


def gemini_messages(row):
    log, session = Log(), ""
    folder = gemini_project(row.get("cwd"))
    if not folder:
        return log, session, None
    since = proc_started_at(row) - 5
    chats = sorted((f for f in folder.glob("chats/session-*.json") if f.stat().st_mtime >= since), key=lambda f: f.stat().st_mtime)
    if chats:
        try:
            chat = json.loads(chats[-1].read_text())
        except (OSError, ValueError):
            chat = {}
        session = chat.get("sessionId", "")
        for m in chat.get("messages") or []:
            at, text = iso(m.get("timestamp")), m.get("content")
            if isinstance(text, list):
                text = "\n".join(p.get("text", "") for p in text if isinstance(p, dict))
            text = text if isinstance(text, str) else ""
            if m.get("type") == "user":
                prompt = clean_prompt(text)
                if prompt:
                    log.add("user", prompt, at)
            elif m.get("type") == "gemini":
                log.add("agent", text, at)
                for call in m.get("toolCalls") or []:
                    log.add("tool", tool_line(call.get("displayName") or call.get("name", "tool"), call.get("args") or {}), at)
            elif m.get("type") in ("error", "info"):
                if not log.note_limit(text, at) and m.get("type") == "error":
                    log.add("note", text, at, kind="error")
        return log, session, chats[-1]
    try:
        entries = json.loads((folder / "logs.json").read_text())
    except (OSError, ValueError):
        entries = []
    entries = [e for e in entries if isinstance(e, dict) and e.get("type") == "user" and (iso(e.get("timestamp")) or 0) >= since]
    for e in entries:
        session = e.get("sessionId", session)
        prompt = clean_prompt(e.get("message", ""))
        if prompt:
            log.add("user", prompt, iso(e.get("timestamp")))
    return log, session, folder / "logs.json"


def agy_messages(row):
    log, session = Log(), ""
    path = home() / ".gemini/antigravity-cli/history.jsonl"
    since = proc_started_at(row) - 5
    try:
        entries = list(tail_lines(path, 8 << 20))
    except OSError:
        return log, session, None
    for e in entries:
        at = iso(e.get("timestamp"))
        if e.get("workspace") != row.get("cwd") or (at or 0) < since:
            continue
        session = e.get("conversationId") or session
        log.add("user", e.get("display", ""), at)
    return log, session, path


# ---------------------------------------------------------------- public

def locate(row):
    """(transcript path or None, extra) for a dashboard row."""
    tool = row.get("provider")
    if tool == "claude":
        return claude_file(row)
    if tool == "codex":
        return codex_file(row), None
    return None, None


def read(row, subagent=None, fork_of=None):
    """The conversation of a session (or of one of its subagents) for the dashboard."""
    tool = row.get("provider")
    out = dict(provider=tool, name=NAMES.get(tool, tool), session="", status="", title="", messages=[], subagents=[],
               limit="", partial=False, source="", can_fork=False)
    if tool == "claude":
        path, state = claude_file(row)
        if state:
            out.update(session=state.get("sessionId", ""), status=state.get("status", ""), title=state.get("name", ""))
        forked = False
        if not path and fork_of and re.fullmatch(r"[A-Za-z0-9-]{8,80}", fork_of):
            # A fork writes its own transcript only from its first prompt: show what it was forked from until then.
            path = next((home() / ".claude/projects").glob("*/" + fork_of + ".jsonl"), None)
            forked = bool(path)
        if not path:
            return out
        log, subs = claude_messages(path)
        out["subagents"] = claude_subagents(path, subs)
        if subagent:
            target = path.with_suffix("") / "subagents" / ("agent-" + subagent + ".jsonl")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", subagent) or not target.is_file():
                raise KeyError("Unknown subagent")
            log, _ = claude_messages(target, sidechain=True)
        out["session"] = out["session"] or path.stem
        out["can_fork"] = True
        if forked:
            log.add("note", "Forked from this conversation. Its own messages show up from the first prompt.")
    elif tool == "codex":
        path = codex_file(row)
        if not path:
            return out
        log, out["session"] = codex_messages(path)
        out["can_fork"] = bool(out["session"])
    elif tool == "gemini":
        log, out["session"], path = gemini_messages(row)
        out["partial"] = bool(path and path.name == "logs.json")
    elif tool == "agy":
        log, out["session"], path = agy_messages(row)
        out["partial"] = True
    else:
        return out
    if subagent and tool != "claude":
        raise KeyError("Unknown subagent")
    items = log.items
    out["total"] = len(items)
    out["messages"] = items[-MAX_MESSAGES:]
    # Still stuck at a usage limit: the newest limit notice has no reply from the agent after it.
    hit = max((i for i, m in enumerate(items) if m.get("kind") == "limit"), default=-1)
    out["limit"] = log.limit if hit >= 0 and not any(m["role"] == "agent" for m in items[hit + 1:]) else ""
    out["source"] = str(path) if path else ""
    return out


def last_prompt(row):
    """The newest prompt the user gave this session (for the list), cheaply."""
    tool = row.get("provider")
    try:
        if tool == "claude":
            path, _ = claude_file(row)
            if not path:
                return ""
            stat = path.stat()
            key = (str(path), stat.st_size, stat.st_mtime)
            if _prompt_cache.get(str(path), (None,))[0] == key:
                return _prompt_cache[str(path)][1]
            prompt, fallback = "", ""
            for d in reverse_records(path):
                kind = d.get("type")
                if kind == "last-prompt" and d.get("lastPrompt") and not fallback:
                    fallback = d["lastPrompt"]   # can lag behind prompts queued while the agent was busy
                    continue
                if kind == "attachment" and (d.get("attachment") or {}).get("type") == "queued_command":
                    blocks = d["attachment"].get("prompt")
                    text = blocks if isinstance(blocks, str) else "\n".join(
                        b.get("text", "") for b in blocks or [] if isinstance(b, dict) and b.get("type") == "text")
                elif kind == "user" and not (d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary")):
                    content = (d.get("message") or {}).get("content")
                    text = content if isinstance(content, str) else "\n".join(
                        b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")
                else:
                    continue
                text = clean_prompt(text)
                if text and not text.startswith("[Request interrupted"):
                    prompt = text
                    break
            result = clip(prompt or clean_prompt(fallback) or "", 240)
            _prompt_cache[str(path)] = (key, result)
            return result
        if tool == "codex":
            path = codex_file(row)
            if not path:
                return ""
            prompt = ""
            for d in tail_lines(path, 4 << 20):
                p = d.get("payload") or {}
                if d.get("type") == "response_item" and p.get("type") == "message" and p.get("role") == "user":
                    text = clean_prompt("\n".join(c.get("text", "") for c in p.get("content") or [] if isinstance(c, dict)))
                    if text:
                        prompt = text
            return clip(prompt, 240)
        log = (gemini_messages(row) if tool == "gemini" else agy_messages(row))[0] if tool in ("gemini", "agy") else Log()
        users = [m for m in log.items if m["role"] == "user"]
        return clip(users[-1]["text"], 240) if users else ""
    except (OSError, ValueError, KeyError):
        return ""


def markdown(row, convo):
    """The conversation as a Markdown file, for exporting or handing over to another agent."""
    stamp = time.strftime("%Y-%m-%d %H:%M")
    lines = ["# " + (convo.get("title") or "Session") + " · " + convo["name"], "",
             "- Folder: `" + (row.get("cwd") or "?") + "`",
             "- Agent: " + convo["name"] + (" (session `" + convo["session"] + "`)" if convo.get("session") else ""),
             "- Exported by Idlebeat: " + stamp]
    if convo.get("limit"):
        lines.append("- Stopped: " + convo["limit"])
    if convo.get("partial"):
        lines.append("- Only the user's prompts are recorded for this CLI; the agent's replies aren't.")
    if convo.get("total", 0) > len(convo["messages"]):
        lines.append("- Showing the last %d of %d entries." % (len(convo["messages"]), convo["total"]))
    lines.append("")
    for m in convo["messages"]:
        when = time.strftime(" · %H:%M", time.localtime(m["at"])) if m.get("at") else ""
        if m["role"] == "user":
            lines += ["## User" + when, "", m["text"], ""]
        elif m["role"] == "agent":
            lines += ["### " + convo["name"] + when, "", m["text"], ""]
        elif m["role"] == "tool":
            lines += ["- `" + m["text"].replace("`", "'") + "`"]
        else:
            lines += ["", "> " + m["text"].replace("\n", "\n> "), ""]
    subs = convo.get("subagents") or []
    if subs:
        lines += ["", "## Subagents", ""]
        for s in subs:
            lines.append("- **%s** (%s, %s)" % (s["description"], s.get("type") or "agent", s["status"]))
    return "\n".join(lines).rstrip() + "\n"


def handoff_prompt(from_name, file_name, limit, note):
    text = ("You're taking over a coding session that was running in %s%s. The conversation so far (the user's "
            "requests word for word, the replies and the tools used) is in %s. Read it first, then tell me in a few "
            "lines where things stand, and carry on with the user's last request." %
            (from_name, " and stopped: " + limit if limit else "", file_name))
    if note:
        text += "\n\n" + note.strip()
    return text


def glance(row):
    """For the session list: the newest prompt and how many subagents are running."""
    out = dict(prompt=last_prompt(row), subagents=0)
    if row.get("provider") == "claude":
        try:
            path, _ = claude_file(row)
            folder = path.with_suffix("") / "subagents" if path else None
            for meta_file in folder.glob("*.meta.json") if folder else []:
                meta = json.loads(meta_file.read_text())
                transcript = meta_file.with_name(meta_file.name.replace(".meta.json", ".jsonl"))
                if not meta.get("finished") and transcript.exists() and time.time() - transcript.stat().st_mtime < 30 * 60:
                    out["subagents"] += 1
        except (OSError, ValueError):
            pass
    return out


def handoff_file(row, convo):
    """Write the hand-over notes into <session folder>/.idlebeat/ (git-ignored) and return their path."""
    folder = Path(row["cwd"])
    notes = folder / ".idlebeat"
    notes.mkdir(exist_ok=True)
    ignore = notes / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# Idlebeat hand-over notes: not part of the project\n*\n")
    file = notes / ("handoff-%s-%s.md" % (row.get("provider"), time.strftime("%Y%m%d-%H%M%S")))
    file.write_text(markdown(row, convo))
    return file


if __name__ == "__main__":
    # Used by the Mac app for "This Mac":  conversation.py read|export|handoff '<row json>' [arg]
    action, row = sys.argv[1], json.loads(sys.argv[2])
    arg = sys.argv[3] if len(sys.argv) > 3 else ""
    try:
        if action == "read":
            print(json.dumps(read(row, arg or None)))
        elif action == "export":
            target = Path(arg)
            target.write_text(markdown(row, read(row)))
            print(json.dumps(dict(file=str(target))))
        elif action == "handoff":
            convo = read(row)
            file = handoff_file(row, convo)
            note = arg
            print(json.dumps(dict(file=str(file), session=convo.get("session", ""),
                                  prompt=handoff_prompt(convo["name"], ".idlebeat/" + file.name, convo.get("limit"), note))))
    except KeyError as e:
        print(json.dumps(dict(error=str(e))))
        sys.exit(2)
