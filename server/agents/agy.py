"""Antigravity's CLI, agy.

  ~/.gemini/antigravity-cli/conversations/<id>.db       every conversation: one row per step, in protobuf
  ~/.gemini/antigravity-cli/conversation_summaries.db   their titles and folders
"""
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

import state
import transcript
from agents import base
from agents.base import Agent, Past, Ref, SESSION_ID, model, read_json, sorted_efforts
from transcript import Log, clean_prompt, clip, iso, one_line, tool_line

PROMPT, REPLY, COMPACTED = 14, 15, 23   # step types
ASK = 15 * 60           # how often `agy usage` is asked: it takes seconds, and no tokens
LEVEL = re.compile(r"^(.+)-(low|medium|high|xhigh|max)$")


def fields(blob):
    """The fields of a protobuf message: {number: [ints and bytes]}. Unknown or broken input gives what could be read."""
    out, i, n = {}, 0, len(blob or b"")

    def varint(i):
        shift = value = 0
        while True:
            byte = blob[i]
            i += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128 or shift > 70:
                return value, i
    try:
        while i < n:
            key, i = varint(i)
            number, wire = key >> 3, key & 7
            if wire == 0:
                value, i = varint(i)
            elif wire == 2:
                size, i = varint(i)
                value, i = bytes(blob[i:i + size]), i + size
            elif wire in (1, 5):
                i += 8 if wire == 1 else 4
                continue
            else:
                break
            out.setdefault(number, []).append(value)
    except IndexError:
        pass
    return out


def sub(message, *path):
    """The last value at a path of field numbers, None when it isn't there."""
    for number in path:
        if not isinstance(message, dict):
            message = fields(message) if isinstance(message, bytes) else {}
        values = message.get(number)
        if not values:
            return None
        message = values[-1]
    return message


def text(value):
    return value.decode(errors="replace") if isinstance(value, bytes) else ""


def connect(path):
    db = sqlite3.connect("file:%s?mode=ro" % str(path).replace("?", "%3f"), uri=True, timeout=2)
    return db


class Agy(Agent):
    id = command = "agy"
    name, short, vendor, color = "Antigravity", "agy", "Google", "#b99cff"
    headless_flags = frozenset({"-p", "--print"})
    efforts = ("low", "medium", "high", "xhigh")
    can_resume = can_summarise = slow_models = asks_limit = True
    not_sessions = frozenset({"models", "usage"})   # asked now and then by Idlebeat and by Juice
    compact_command = "/compact"

    def __init__(self):
        self._usage, self._prompts = transcript.ByFile(), transcript.ByFile()
        self._last_models = []
        self._asked = 0.0

    def owns(self, executable, argv):
        if any(a == "--hub" or a.startswith("--hub-") for a in argv[1:]):
            return False   # the IDE's background hub, not a session
        return super().owns(executable, argv)

    def argv(self, prompt="", resume="", fork=False, model="", effort=""):
        out = self.program()
        if resume:
            out += ["--conversation", resume]
        out += self._options(model, effort)
        return out + (["-i", prompt] if prompt else [])

    def _options(self, ident, effort):
        if not ident:
            return ["--effort", effort] if effort else []
        family = next((m for m in self._last_models if m["id"] == ident), None)
        if family and family["efforts"]:
            return ["--model", ident + "-" + (effort or family["default_effort"])]
        return ["--model", ident] + (["--effort", effort] if effort else [])

    def summarise(self, task, file, out, model="", effort=""):
        return self.program() + self._options(model, effort) + ["--mode", "plan", "-p", task + "\n\nThe transcript is in the file " + str(file) +
                                                                ". Read all of it, then print the summary itself as your reply."], ""

    # ------------------------------------------------------------ models

    def models(self):
        run = subprocess.run(self.program() + ["models"], capture_output=True, text=True, timeout=40, cwd=str(self._anywhere()))
        families, order = {}, []
        for line in run.stdout.splitlines():
            ident, _, label = line.strip().partition("\t")
            if not re.fullmatch(r"[a-z0-9][\w.-]+", ident):
                continue
            level = LEVEL.match(ident)
            key = level.group(1) if level else ident
            if key not in families:
                families[key] = model(key, (re.sub(r"\s*\([^)]*\)\s*$", "", label) if level else label).strip() or key)
                order.append(key)
            if level:
                families[key]["efforts"].append(level.group(2))
        for m in families.values():
            m["efforts"] = sorted_efforts(m["efforts"])
            if m["efforts"]:
                m["default_effort"] = next((e for e in ("medium", "high") if e in m["efforts"]), m["efforts"][0])
        self._last_models = [families[k] for k in order]
        return self._last_models

    def remember(self, models):
        self._last_models = models

    def _anywhere(self):
        desktop = transcript.home() / "Desktop"
        return desktop if desktop.is_dir() else transcript.home()

    def default(self):
        chosen = (read_json(self.folder() / "settings.json") or {}).get("model") or ""
        m = re.match(r"(.+?)\s*\((\w+)\)$", chosen)   # "Gemini 4 Neon (XHigh)"
        name, effort = (m.group(1), m.group(2).lower()) if m else (chosen, "")
        return dict(model=next((f["id"] for f in self._last_models if f["name"] == name), ""), effort=effort, name=name)

    def model_name(self, ident):
        found = next((m["name"] for m in self._last_models if m["id"] == ident), "")
        return found or re.sub(r"(?<=\d) (?=\d$)", ".", (ident or "").replace("-", " ").title())

    def told(self, args):
        """gemini-4-neon-xhigh is the model gemini-4-neon at xhigh."""
        out = super().told(args)
        level = LEVEL.match(out.get("model", ""))
        return dict(model=level.group(1), effort=level.group(2)) if level else out

    # ------------------------------------------------------------ whose limit

    def limits(self):
        """agy writes its limits nowhere, so it is asked now and then, by the service only (it would outlive a command in a shell)."""
        if base.asking and time.time() - self._asked > ASK and self.which():
            self._asked = time.time()
            threading.Thread(target=self._ask, daemon=True).start()
        try:
            return json.loads(state.setting("agy_usage")) or None
        except ValueError:
            return None

    def _ask(self):
        try:
            run = subprocess.run(self.program() + ["usage", "--json"], capture_output=True, text=True, timeout=60, cwd=str(self._anywhere()))
            windows = self._windows(json.loads(run.stdout))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as e:
            print("agy usage: %s" % type(e).__name__)
            return
        if windows:
            state.setting("agy_usage", json.dumps(dict(account=self._email(), plan="", at=time.time(), windows=windows)))

    @staticmethod
    def _windows(said):
        """Gemini's own models share one limit; the others it offers have another."""
        groups = said["command"]["data"]["groups"]
        group = next((g for g in groups if "gemini" in str(g.get("name") or g.get("display_name")).lower()), groups[0])
        out = []
        for b in group["buckets"]:
            title, minutes = {"weekly": ("Week", 10080), "5h": ("5 hours", 300)}.get(b.get("window"), (str(b.get("window") or "Limit"), 0))
            if not b.get("disabled") and isinstance(b.get("remaining_fraction"), (int, float)):
                out.append(dict(title=title, minutes=minutes, used=100 - 100 * b["remaining_fraction"], resets_at=iso(b.get("reset_time")) or 0))
        return out

    def _email(self):
        """The account it signed in with, from the newest log that says so."""
        for log in sorted((self.folder() / "log").glob("*.log"), key=lambda f: f.name, reverse=True)[:5]:
            found = re.findall(r"applyAuthResult: email=([^\s,]+@[^\s,]+)", log.read_text(errors="replace"))
            if found:
                return found[-1]
        return ""

    # ------------------------------------------------------------ sessions

    def folder(self):
        return transcript.home() / ".gemini/antigravity-cli"

    def _file(self, session):
        path = self.folder() / "conversations" / (session + ".db")
        return path if path.is_file() else None

    def _summaries(self, session=""):
        path = self.folder() / "conversation_summaries.db"
        if not path.is_file():
            return []
        query = ("SELECT conversation_id, title, preview, workspace_uris, last_modified_time FROM conversation_summaries"
                 " WHERE nesting_depth = 0" + (" AND conversation_id = ?" if session else ""))
        try:
            db = connect(path)
            try:
                return db.execute(query, (session,) if session else ()).fetchall()
            finally:
                db.close()
        except sqlite3.Error:
            return []

    @staticmethod
    def _cwd(uris):
        try:
            first = json.loads(uris)[0]
        except (ValueError, IndexError, TypeError, KeyError):
            return ""
        return unquote(urlsplit(first).path) if isinstance(first, str) else ""

    def find(self, session):
        if not SESSION_ID.match(session or ""):
            return None
        path = self._file(session)
        if not path:
            return None
        row = next(iter(self._summaries(session)), None)
        return Ref(self.id, session, path, self._cwd(row[3]) if row else "", one_line(row[1] or row[2], 120) if row else "")

    def locate(self, row):
        session = ""
        for f in transcript.open_files(row["pid"]):
            m = re.search(r"/antigravity-cli/(?:conversations|presence)/([A-Za-z0-9-]{6,})\.(?:db|lock)", f)
            if m:
                session = m.group(1)
                break
        if not session and row.get("resumed"):
            session = row["resumed"]
        if not session:
            session = self._from_history(row)
        ref = self.find(session) if session else None
        if ref:
            ref.cwd = row.get("cwd") or ref.cwd
            return ref
        return Ref(self.id, cwd=row.get("cwd") or "", since=transcript.started_at(row) - 5, partial=True)

    def status(self, row):
        ref = self.locate(row)
        if not ref.session:
            return None
        try:
            db = connect(self.folder() / "conversation_summaries.db")
            try:
                found = db.execute("SELECT status FROM conversation_summaries WHERE conversation_id = ?", (ref.session,)).fetchone()
            finally:
                db.close()
        except sqlite3.Error:
            return None
        word = (found[0] or "") if found else ""
        return "busy" if word.endswith("_RUNNING") else "idle" if word.endswith("_IDLE") else None

    def _history(self, row):
        since = transcript.started_at(row) - 5
        try:
            for e in transcript.tail_lines(self.folder() / "history.jsonl", 8 << 20):
                if e.get("workspace") == row.get("cwd") and (iso(e.get("timestamp")) or 0) >= since:
                    yield e
        except OSError:
            return

    def _from_history(self, row):
        session = ""
        for e in self._history(row):
            session = e.get("conversationId") or session
        return session

    def past(self):
        out = []
        for session, title, preview, uris, when in self._summaries():
            path = self._file(session)
            if not path:
                continue
            try:
                use, (prompt, first) = self._cached_usage(path), self._prompts.get(self._fresh(path), lambda: self._read_prompts(path))
                stat = path.stat()
            except (OSError, sqlite3.Error):
                continue
            if not prompt:
                continue
            out.append(Past(self.id, session, self._cwd(uris), one_line(title or preview or prompt, 120), one_line(prompt, 240), path=path,
                            created=first or 0, updated=iso(when) or stat.st_mtime, size=stat.st_size, model=use["model"], effort=use["effort"],
                            used=use["used"], window=use["window"]))
        return out

    # ------------------------------------------------------------ what was said

    def log(self, ref):
        log = Log()
        if not ref.path:
            for e in self._history(dict(cwd=ref.cwd, age=max(0, time.time() - ref.since - 5) if ref.since else 0)):
                log.add("user", e.get("display", ""), iso(e.get("timestamp")))
            return log, []
        db = connect(ref.path)
        try:
            for kind, payload, meta, error in db.execute("SELECT step_type, step_payload, metadata, error_details FROM steps ORDER BY idx"):
                at = sub(meta, 1, 1)
                if kind == PROMPT:
                    log.add("user", clean_prompt(text(sub(payload, 19, 2))), at)
                elif kind == REPLY:
                    reply = fields(sub(payload, 20) or b"")
                    log.add("agent", text(sub(reply, 1)), at)
                    for call in reply.get(7, []):
                        name = text(sub(call, 2)) or "tool"
                        log.add("tool", tool_line(name, text(sub(call, 3))), at, tool=name)
                    if error:
                        log.note_limit("".join(c for c in error.decode(errors="ignore") if c.isprintable())[:600], at)
                elif kind == COMPACTED:
                    log.add("note", "Conversation compacted", at, kind="compact")
        except sqlite3.Error:
            pass
        finally:
            db.close()
        return log, []

    def _read_prompts(self, path):
        """(the newest prompt, when the first one was sent)"""
        db = connect(path)
        try:
            rows = db.execute("SELECT step_payload, metadata FROM steps WHERE step_type = ? ORDER BY idx DESC", (PROMPT,)).fetchall()
        finally:
            db.close()
        newest = next((t for t in (clean_prompt(text(sub(p, 19, 2))) for p, _ in rows) if t and not re.fullmatch(r"/\w+", t)), "")
        return clip(newest, 240), sub(rows[-1][1], 1, 1) if rows else 0

    def last_prompt(self, ref):
        try:
            return self._prompts.get(self._fresh(ref.path), lambda: self._read_prompts(ref.path))[0] if ref.path else super().last_prompt(ref)
        except (OSError, sqlite3.Error):
            return ""

    # ------------------------------------------------------------ context

    def usage(self, ref):
        try:
            return self._cached_usage(ref.path) if ref.path else {}
        except (OSError, sqlite3.Error):
            return {}

    def _cached_usage(self, path):
        return self._usage.get(self._fresh(path), lambda: self._read_usage(path))

    @staticmethod
    def _fresh(path):
        """The file that changes when a conversation grows: while it runs, its write-ahead log."""
        wal = Path(str(path) + "-wal")
        return wal if wal.exists() and os.path.getsize(wal) else path

    def _read_usage(self, path):
        out = dict(used=0, window=0, model="", effort="")
        db = connect(path)
        try:
            for kind, meta in db.execute("SELECT step_type, metadata FROM steps WHERE step_type IN (?, ?) ORDER BY idx DESC LIMIT 1", (REPLY, COMPACTED)):
                if kind == REPLY:   # after a compaction the next reply says how much is left
                    use = fields(sub(meta, 9) or b"")
                    out["used"] = sum(v for n in (2, 3, 5) for v in use.get(n, [])[-1:] if isinstance(v, int))
            for (data,) in db.execute("SELECT data FROM gen_metadata ORDER BY idx DESC LIMIT 1"):
                about = fields(sub(data, 3) or b"")
                ident, window = text(sub(about, 28)), sub(about, 6)
                level = LEVEL.match(ident)
                out["model"], out["effort"] = level.groups() if level else (ident, "")
                out["window"] = window if isinstance(window, int) else 0
        finally:
            db.close()
        return out
