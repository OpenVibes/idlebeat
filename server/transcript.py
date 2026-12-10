"""Reading the files agent CLIs keep: shared by the adapters in agents/.

Nothing here knows about a particular CLI. Everything is read-only.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LIMIT = re.compile(r"usage limit|limit reached|hit your (usage |rate )?limit|rate.?limit|quota (exceeded|exhausted)|"
                   r"out of (credits|usage)|resets? (at|in) \d|insufficient_quota|RESOURCE_EXHAUSTED", re.I)
TAIL = 24 << 20          # parse at most the last 24 MB of a transcript
MAX_TEXT = 6000          # characters kept per message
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


def started_at(row):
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


# ---------------------------------------------------------------- text

def clip(text, n=MAX_TEXT):
    text = text.strip()
    return text if len(text) <= n else text[:n].rstrip() + " …"


def one_line(text, n=200):
    return clip(re.sub(r"\s+", " ", text or ""), n)


def clean_prompt(text):
    """A user turn as the person typed it, or '' for turns the CLI wrote itself."""
    text = re.sub(r"<(system-reminder|ide_opened_file|ide_selection|ide_diagnostics)>.*?</\1>", "", text or "", flags=re.S).strip()
    command = re.search(r"<command-name>(.*?)</command-name>", text, re.S)
    if command:
        args = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
        text = (command.group(1).strip() + " " + (args.group(1).strip() if args else "")).strip()
    if not text or text.startswith(SKIP_PROMPT) or re.match(r"/(compact|compress)\b", text):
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
        for key in ("command", "cmd", "CommandLine", "file_path", "filePath", "path", "Path", "absolute_path", "notebook_path",
                    "pattern", "url", "query", "Query", "description", "skill", "prompt"):
            value = args.get(key)
            if isinstance(value, list):
                value = " ".join(map(str, value))
            if value:
                return name + ": " + clip(str(value).splitlines()[0] if str(value).strip() else str(value), 180)
    return name


def joined(content):
    """The text of a message whose content is a string or a list of {text} blocks."""
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and isinstance(b.get("text"), str))


def iso(ts):
    """'2026-12-09T10:00:00.000Z' or epoch s/ms -> epoch seconds (float), else None."""
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return ts / 1000 if ts > 1e11 else float(ts)
    if isinstance(ts, str):
        try:
            from datetime import datetime
            # Python before 3.11 only reads 3 or 6 digits of a second (agy writes 9).
            text = re.sub(r"(\.\d{6})\d+", r"\1", ts.replace("Z", "+00:00"))
            text = re.sub(r"\.(\d{1,5})(?=[+-]|$)", lambda m: "." + m.group(1).ljust(6, "0"), text)
            return datetime.fromisoformat(text).timestamp()
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------- JSON lines

def _parse(raw):
    if raw.strip():
        try:
            d = json.loads(raw)
        except ValueError:
            return None
        return d if isinstance(d, dict) else None
    return None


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
        d = _parse(raw)
        if d is not None:
            yield d


def head_lines(path, limit=512 << 10):
    """The first records of a file: where it ran and what it was asked first."""
    with open(path, "rb") as f:
        data = f.read(limit)
        more = bool(f.read(1))
    lines = data.split(b"\n")
    for raw in lines[:-1] if more else lines:
        d = _parse(raw)
        if d is not None:
            yield d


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
                d = _parse(raw)
                if d is not None:
                    yield d


class ByFile:
    """Remembers one answer per file until the file changes."""

    def __init__(self, keep=2000):
        self.known, self.keep = {}, keep

    def get(self, path, make):
        stat = Path(path).stat()
        stamp = (stat.st_size, stat.st_mtime)
        hit = self.known.get(str(path))
        if hit and hit[0] == stamp:
            return hit[1]
        value = make()
        if len(self.known) >= self.keep:
            self.known.clear()
        self.known[str(path)] = (stamp, value)
        return value


# ---------------------------------------------------------------- a conversation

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

    def stuck(self):
        """The usage-limit notice the session still sits at: the newest one, with no reply after it."""
        hit = max((i for i, m in enumerate(self.items) if m.get("kind") == "limit"), default=-1)
        return self.limit if hit >= 0 and not any(m["role"] == "agent" for m in self.items[hit + 1:]) else ""
