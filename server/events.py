"""What changed since the phone last looked: a short feed of session events for notifications.

A watcher thread scans the sessions every few seconds and turns state changes into events:

  started   a new agent session appeared
  finished  a session stopped working: its turn is over and it waits for you
  waiting   Claude Code says the session needs you (a permission prompt, a question)
  limit     a session stopped at a usage limit
  ended     the session's process exited
  file      an agent sent a file (MCP send_file)
  note      an agent sent a note (MCP send_note)
  down      an agent of the hierarchy stopped without finishing its work (see crew.py)

Events live in memory only. Each server start gets a new boot id, so a client that sees a different
boot id knows the numbering started over.
"""
import collections
import secrets
import threading
import time

HOLD = 20          # seconds of quiet CPU before a CPU-judged session counts as idle (same as the dashboard)
MIN_WORK = 8       # a burst shorter than this isn't a turn worth a notification
KEEP = 300

BOOT = secrets.token_hex(4)
_lock = threading.Lock()
_events = collections.deque(maxlen=KEEP)
_seq = 0


def emit(kind, **fields):
    global _seq
    with _lock:
        _seq += 1
        event = dict(seq=_seq, at=time.time(), kind=kind, **fields)
        _events.append(event)
        return event


def since(seq, boot, operator=True):
    """Events after seq. No boot (a client's first look): nothing old, just where the feed is now.
    Another boot: the server restarted, so everything since this start is new to the client."""
    with _lock:
        if not boot:
            found = []
        elif boot != BOOT:
            found = list(_events)
        else:
            found = [e for e in _events if e["seq"] > seq]
        current = _seq
    if not operator:   # viewers see that something happened, not what was said or sent
        found = [dict(e, text="", title="") for e in found if e["kind"] not in ("file", "note")]
    return dict(boot=BOOT, seq=current, events=found)


def reset():
    """For tests."""
    global _seq, BOOT
    with _lock:
        _events.clear()
        _seq = 0
        BOOT = secrets.token_hex(4)


class Watcher:
    """Turns successive session scans into events.

    status(row) -> Claude Code's own status for the session ("busy", "idle", or something else that
    means it is waiting for the user), or None when the CLI doesn't report one; then CPU decides.
    stamp(row) -> when that status last changed (Claude's statusUpdatedAt), so a turn that started and
    ended between two scans is still noticed.
    detail(row) -> dict(text=last agent reply, limit=usage-limit text, title=session name), looked up
    only when a turn ends or the session starts waiting (it reads the transcript).
    """

    def __init__(self, status=lambda row: None, detail=lambda row: {}, stamp=lambda row: None):
        self.status, self.detail, self.stamp = status, detail, stamp
        self.known = None    # pid -> state, None before the first scan
        self.emitted = []

    def _emit(self, kind, row, **extra):
        fields = dict(pid=row["pid"], provider=row["provider"], cwd=row["cwd"], tmux=row.get("tmux", ""),
                      title=extra.pop("title", ""), text=extra.pop("text", ""))
        fields.update(extra)
        self.emitted.append(emit(kind, **fields))

    def observe(self, rows, now=None):
        now = time.time() if now is None else now
        first = self.known is None
        known = self.known or {}
        current = {}
        for row in rows:
            pid = row["pid"]
            old = known.get(pid)
            st = dict(old) if old else dict(row=row, busy_since=None, last_busy=None, working=False, status=None, stamp=None)
            st["row"] = row
            status = self.status(row)
            stamp = self.stamp(row) if status is not None else None
            if status is not None:
                busy = status == "busy"
                if busy and not st["working"]:
                    st["busy_since"] = now
                if busy:
                    st["last_busy"] = now
                working = busy
            else:
                if row.get("active"):
                    if not st["working"]:
                        st["busy_since"] = now
                    st["last_busy"] = now
                working = st["last_busy"] is not None and now - st["last_busy"] < HOLD
            if not first:
                if not old:
                    self._emit("started", row)
                # Claude says when its status changed: idle with a newer stamp means a whole turn went by.
                turned = (status == "idle" and old is not None and stamp is not None and old["stamp"] is not None
                          and stamp != old["stamp"] and not old["working"])
                # A session that started with a first prompt may have answered before we first saw it.
                answered_at_start = not old and status == "idle"
                if status not in (None, "busy", "idle") and (not old or old["status"] != status):
                    d = self.detail(row) or {}
                    self._emit("waiting", row, state=status, text=d.get("text", ""), title=d.get("title", ""))
                elif turned or answered_at_start or (status is not None and st["working"] and not working):
                    d = self.detail(row) or {}
                    if d.get("limit"):
                        self._emit("limit", row, text=d["limit"], title=d.get("title", ""))
                    elif not answered_at_start or (d.get("text") and d.get("at", 0) >= now - row.get("age", 0) - 5):
                        # (a resumed session already has old replies: only a reply newer than the process counts)
                        self._emit("finished", row, text=d.get("text", ""), title=d.get("title", ""),
                                   worked=int((st["last_busy"] or now) - (st["busy_since"] or now)))
                elif st["working"] and not working and (st["last_busy"] or now) - (st["busy_since"] or now) >= MIN_WORK:
                    d = self.detail(row) or {}
                    if d.get("limit"):
                        self._emit("limit", row, text=d["limit"], title=d.get("title", ""))
                    else:
                        self._emit("finished", row, text=d.get("text", ""), title=d.get("title", ""),
                                   worked=int((st["last_busy"] or now) - st["busy_since"]))
            st["working"], st["status"], st["stamp"] = working, status, stamp
            current[pid] = st
        if not first:
            for pid, st in known.items():
                if pid not in current:
                    self._emit("ended", st["row"])
        self.known = current
        out, self.emitted = self.emitted, []
        return out
