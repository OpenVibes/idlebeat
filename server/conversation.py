"""What a session said, in the form the apps show it: prompts, replies, tool calls, subagents, context.

The adapters in agents/ know where each CLI keeps it. Read-only, and only the dashboard's operators see any of it.
"""
import time
from pathlib import Path

import agents
from agents.base import Ref

MAX_MESSAGES = 400       # messages returned per request (the newest)


def ref_of(row):
    """The conversation a running session is in, or None."""
    agent = agents.get(row.get("provider"))
    try:
        return agent.locate(row) if agent else None
    except (OSError, ValueError):
        return None


def _usage(agent, ref):
    try:
        return (agent.usage(ref) if ref else None) or {}
    except (OSError, ValueError):
        return {}


def fingerprint(agent, ref):
    """Changes with the next reply. (Not with the next prompt, whose effort is already the new one while the model is still the old.)"""
    use = _usage(agent, ref)
    return (use.get("model") or "", use.get("used") or 0)


def context(agent, ref, asked=None):
    """Which model a conversation uses, with which effort, and how full its context window is.
    `asked` is what Idlebeat started it with, which counts until its first reply (see sessions.rows)."""
    use = _usage(agent, ref)
    model, effort, used, window = use.get("model") or "", use.get("effort") or "", use.get("used") or 0, use.get("window") or 0
    if asked and (not model or asked.get("instead_of") == fingerprint(agent, ref)):
        model, effort = asked.get("model") or model, asked.get("effort") or effort
    return dict(model=model, model_name=agent.model_name(model) if model else "", effort=effort,
                context=dict(used=used, window=window, percent=min(100, round(used * 100 / window)) if window else 0))


def read(ref, subagent=None, limit=MAX_MESSAGES, asked=None):
    """A conversation (or one of its subagents') for the apps."""
    agent = agents.get(ref.agent)
    out = dict(provider=ref.agent, name=agents.name(ref.agent), key=ref.key, session=ref.session, status=ref.status, title=ref.title,
               cwd=ref.cwd, messages=[], subagents=[], limit="", partial=ref.partial, source=str(ref.path or ""), can_fork=False)
    if not agent:
        return dict(out, total=0)
    log, out["subagents"] = agent.log(ref)
    if subagent:
        log = agent.subagent_log(ref, subagent)
    out.update(context(agent, ref, asked), can_fork=agent.can_fork and bool(ref.session and ref.path), total=len(log.items),
               messages=log.items[-limit:] if limit else log.items, limit=log.stuck())
    return out


def of(row, subagent=None, fork_of=None, limit=MAX_MESSAGES):
    """The conversation of a running session."""
    ref = ref_of(row)
    if ref is None:
        return read(Ref(row.get("provider") or "", cwd=row.get("cwd") or ""))
    if fork_of and not ref.path:
        # A fork writes its own transcript only from its first prompt: show what it was forked from until then.
        source = agents.get(ref.agent).find(fork_of)
        if source:
            out = read(source, limit=limit)
            out["messages"] = out["messages"] + [dict(role="note", at=None, text="Forked from this conversation. Its own messages show up from the first prompt.")]
            return dict(out, session=ref.session, key=ref.key, status=ref.status)
    return read(ref, subagent, limit, row.get("asked"))


def glance(row):
    """For the session list: the newest prompt, running subagents, the model and how full its context is."""
    agent, ref = agents.get(row.get("provider")), ref_of(row)
    out = dict(prompt="", subagents=0, title="", key="", session="", model="", model_name="", effort="", context=dict(used=0, window=0, percent=0))
    if not agent or not ref:
        return out
    try:
        out.update(prompt=agent.last_prompt(ref), subagents=agent.running_subagents(ref))
    except (OSError, ValueError, KeyError):
        pass
    out.update(context(agent, ref, row.get("asked")), title=ref.title, key=ref.key, session=ref.session)
    return out


# ---------------------------------------------------------------- as a file, for exporting or handing over

def markdown(convo):
    lines = ["# " + (convo.get("title") or "Session") + " · " + convo["name"], "",
             "- Folder: `" + (convo.get("cwd") or "?") + "`",
             "- Agent: " + convo["name"] + (" (session `" + convo["session"] + "`)" if convo.get("session") else "")]
    if convo.get("model"):
        lines.append("- Model: " + convo["model"] + (", " + convo["effort"] + " effort" if convo.get("effort") else ""))
    lines.append("- Exported by Idlebeat: " + time.strftime("%Y-%m-%d %H:%M"))
    if convo.get("limit"):
        lines.append("- Stopped: " + convo["limit"])
    if any(m["role"] == "screen" for m in convo["messages"]):
        lines.append("- Idlebeat can't read this CLI's own files: this is what its terminal showed.")
    elif convo.get("partial"):
        lines.append("- Only the user's prompts are recorded for this CLI; the agent's replies aren't.")
    if convo.get("total", 0) > len(convo["messages"]):
        lines.append("- Showing the last %d of %d entries." % (len(convo["messages"]), convo["total"]))
    lines.append("")
    for m in convo["messages"]:
        when = time.strftime(" · %Y-%m-%d %H:%M", time.localtime(m["at"])) if m.get("at") else ""
        if m["role"] == "user":
            lines += ["## User" + when, "", m["text"], ""]
        elif m["role"] == "agent":
            lines += ["### " + convo["name"] + when, "", m["text"], ""]
        elif m["role"] == "tool":
            lines += ["- `" + m["text"].replace("`", "'") + "`"]
        elif m["role"] == "screen":
            lines += ["````", m["text"], "````", ""]
        else:
            lines += ["", "> " + m["text"].replace("\n", "\n> "), ""]
            if m.get("summary"):
                lines += ["The earlier part of the conversation, as compacted at this point:", "", m["summary"], ""]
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


def notes_folder(folder):
    """<folder>/.idlebeat/, which git ignores."""
    notes = Path(folder) / ".idlebeat"
    notes.mkdir(exist_ok=True)
    ignore = notes / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# Idlebeat hand-over notes: not part of the project\n*\n")
    return notes


def handoff_file(folder, convo):
    """Write a conversation into <folder>/.idlebeat/ for another agent to read, and return the path."""
    file = notes_folder(folder) / ("handoff-%s-%s.md" % (convo["provider"], time.strftime("%Y%m%d-%H%M%S")))
    file.write_text(markdown(convo))
    return file
