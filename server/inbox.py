"""Files and notes that agents send to the apps, with Idlebeat's MCP tools."""
import mimetypes
import os
import secrets
import shutil
import sqlite3
import time
import zipfile
from pathlib import Path

import crew
import events
import places
import state
from launch import Refused

MAX_FILE = 200 << 20
SKIP = (".git", "node_modules", "__pycache__", ".venv", "build", ".dart_tool")


def items(unseen_only=False):
    with state.database() as db:
        query = "SELECT id,kind,name,size,mime,note,source,sender,created,seen FROM inbox"
        found = db.execute(query + (" WHERE seen=0" if unseen_only else "") + " ORDER BY created DESC LIMIT 200").fetchall()
    keys = ("id", "kind", "name", "size", "mime", "note", "source", "sender", "created", "seen")
    out = [dict(zip(keys, i)) for i in found]
    for item in out:
        item["seen"] = bool(item["seen"])
        if item["kind"] == "file":
            item["url"] = state.link("file", item["id"], item["name"])
    return out


def sendable(value):
    """Resolve a path an agent asks to send. Hidden folders in home (keys, tokens, configs) are never sent, and
    on a PC with agent-jail only what sandboxed agents can see anyway: ~/Desktop and the folders granted to them."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Give the absolute path of the file or folder.")
    path = Path(os.path.expanduser(value.strip()))
    if not path.is_absolute():
        raise ValueError("Give an absolute path, for example " + str(Path.home() / "Desktop/report.pdf"))
    home = Path.home().resolve()
    lexical = Path(os.path.normpath(path))
    if home in lexical.parents and lexical.relative_to(home).parts[0].startswith("."):
        raise ValueError("Files in hidden folders of the home folder (keys, tokens, settings) can't be sent.")
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError("No such file: " + value)
    if home not in real.parents:
        raise ValueError("Only files inside the home folder can be sent.")
    if real.relative_to(home).parts[0].startswith("."):
        raise ValueError("Files in hidden folders of the home folder (keys, tokens, settings) can't be sent.")
    if not places.seen_by_agents(real):
        raise ValueError("That path is outside what agents can see here (~/Desktop and granted folders).")
    if not (real.is_file() or real.is_dir()):
        raise ValueError("Only regular files and folders can be sent.")
    return real


def store(real, note, sender):
    ident = secrets.token_hex(8)
    folder = state.STATE / "inbox" / ident
    folder.mkdir(mode=0o700, parents=True)
    try:
        if real.is_dir():
            name = real.name + ".zip"
            total, count = 0, 0
            with zipfile.ZipFile(folder / name, "w", zipfile.ZIP_DEFLATED) as z:
                for root, dirs, files in os.walk(real):
                    dirs[:] = [d for d in dirs if d not in SKIP]
                    for f in files:
                        p = Path(root, f)
                        if p.is_symlink() or not p.is_file():
                            continue
                        total += p.stat().st_size
                        count += 1
                        if total > MAX_FILE or count > 20000:
                            raise ValueError("That folder is too big to send (over 200 MB).")
                        z.write(p, p.relative_to(real.parent))
        else:
            if real.stat().st_size > MAX_FILE:
                raise ValueError("That file is too big to send (over 200 MB).")
            name = real.name
            shutil.copyfile(real, folder / name)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    size = (folder / name).stat().st_size
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    with state.database() as db:
        db.execute("INSERT INTO inbox VALUES (?,?,?,?,?,?,?,?,?,0)",
                   (ident, "file", name, size, mime, (note or "")[:500], str(real), sender, time.time()))
    return ident, name, size


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return ("%d %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= 1000


# ---------------------------------------------------------------- MCP

TOOLS = [
    dict(name="send_file", description=(
        "Send a file, or a folder as a zip, from this computer to the user's Idlebeat app, where they can preview "
        "and download it on their phone or Mac. Use it whenever the user asks you to send, share or give them a "
        "file. Give the absolute path. Files up to 200 MB; hidden folders in the home folder can't be sent."),
         inputSchema=dict(type="object", required=["path"], properties=dict(
             path=dict(type="string", description="Absolute path of the file or folder to send"),
             note=dict(type="string", description="One line telling the user what it is")))),
    dict(name="send_note", description=(
        "Show a short message in the user's Idlebeat app inbox: for example that a long task finished, or that "
        "you're waiting for their answer."),
         inputSchema=dict(type="object", required=["text"], properties=dict(
             text=dict(type="string", description="The message, one or two sentences")))),
    dict(name="list_agents", description=(
        "The agents running on the user's computers as a tree: who started whom, what each is doing, on which computer and account, and how "
        "much of its usage limit is left. Each line ends with the agent's id."),
         inputSchema=dict(type="object", properties={})),
    dict(name="link_agent", description=(
        "Show in the user's hierarchy that an agent works for another one. Use it when you start an agent in a way Idlebeat can't follow (over SSH, "
        "in tmux, on another computer). Agents you start as your own child processes, and your subagents, are linked by themselves."),
         inputSchema=dict(type="object", required=["agent", "boss"], properties=dict(
             agent=dict(type="string", description="tmux:<session name>, pid:<number>, claude:<session id>, or an id from list_agents"),
             boss=dict(type="string", description="Who it works for, in the same form: usually you"),
             name=dict(type="string", description="A short name for it"), role=dict(type="string", description="For example Lead, Builder, Reviewer"),
             task=dict(type="string", description="What it is working on, one sentence")))),
    dict(name="agent_done", description="Say that an agent of the hierarchy has finished its work, or failed.",
         inputSchema=dict(type="object", required=["agent"], properties=dict(
             agent=dict(type="string", description="Its id, or tmux:<session name>"), ok=dict(type="boolean", description="false when it failed"),
             note=dict(type="string", description="One line on the result")))),
]


def _word(args, key):
    return args[key] if isinstance(args.get(key), str) else ""


def mcp(message, sender, version):
    method, params, ident = message.get("method"), message.get("params") or {}, message.get("id")
    if ident is None:
        return None   # a notification
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = dict(protocolVersion=asked if asked in ("2024-11-05", "2025-03-26", "2025-06-18") else "2025-06-18",
                      capabilities=dict(tools=dict(listChanged=False)), serverInfo=dict(name="idlebeat", version=version),
                      instructions="Idlebeat delivers files and short notes to the user's phone and Mac. When the "
                                   "user asks for a file, send it with send_file. It also shows the user which agent works "
                                   "for which: link the agents you start elsewhere with link_agent.")
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = dict(tools=TOOLS)
    elif method == "tools/call":
        args = params.get("arguments") or {}
        try:
            if params.get("name") == "send_file":
                real = sendable(args.get("path"))
                item, name, size = store(real, str(args.get("note") or ""), sender)
                events.emit("file", id=item, name=name, size=size, text=str(args.get("note") or "")[:600], sender=sender)
                text = "Sent %s (%s) to the user's Idlebeat app." % (name, human(size))
            elif params.get("name") == "send_note":
                body = str(args.get("text") or "").strip()
                if not body:
                    raise ValueError("Write the message in text.")
                item = secrets.token_hex(8)
                with state.database() as db:
                    db.execute("INSERT INTO inbox VALUES (?,?,?,?,?,?,?,?,?,0)",
                               (item, "note", "", 0, "", body[:2000], "", sender, time.time()))
                events.emit("note", id=item, text=body[:600], sender=sender)
                text = "The note is in the user's Idlebeat inbox."
            elif params.get("name") == "list_agents":
                text = crew.outline()
            elif params.get("name") == "link_agent":
                text = "Linked. Its id is " + crew.add(*(_word(args, k) for k in ("agent", "boss", "name", "role", "task")))["id"]
            elif params.get("name") == "agent_done":
                crew.done(_word(args, "agent"), args.get("ok") is not False, _word(args, "note"))
                text = "Noted."
            else:
                return dict(jsonrpc="2.0", id=ident, error=dict(code=-32602, message="Unknown tool"))
            result = dict(content=[dict(type="text", text=text)])
        except (Refused, ValueError, OSError, zipfile.BadZipFile, sqlite3.Error) as e:
            result = dict(content=[dict(type="text", text=str(e))], isError=True)
    else:
        return dict(jsonrpc="2.0", id=ident, error=dict(code=-32601, message="Method not found"))
    return dict(jsonrpc="2.0", id=ident, result=result)
