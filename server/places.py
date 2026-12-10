"""Which folders agents may work in on this computer.

Normally any folder in the home folder. On a server that runs its agents inside agent-jail (a bubblewrap
sandbox), only what the sandbox shows them: ~/Desktop and the folders granted in ~/.config/agent-jail/allow.
"""
import os
from pathlib import Path


def home():
    return Path.home()


def jail():
    """The agent-jail launcher, or None when agents run unsandboxed."""
    script = home() / ".local/share/agent-jail/agent-jail"
    return script if os.access(script, os.X_OK) else None


def roots():
    """The folders sandboxed agents can see, or None when there is no sandbox."""
    if not (home() / ".local/share/agent-jail").is_dir():
        return None
    found = [home().resolve() / "Desktop"]
    try:
        for line in (home() / ".config/agent-jail/allow").read_text().splitlines():
            words = line.split()
            if not words or line.lstrip().startswith("#"):
                continue
            # "rw <path>" or "ro <path>"; a bare path is accepted too
            path = words[1] if words[0] in ("rw", "ro") and len(words) > 1 else words[0]
            if path.startswith(("/", "~")):
                found.append(Path(os.path.expanduser(path)).resolve())
    except OSError:
        pass
    return found


def seen_by_agents(real):
    allowed = roots()
    return allowed is None or any(real == r or r in real.parents for r in allowed)


def launch_folder(value):
    """Where a new session starts: ~/Desktop by default. None when it isn't a folder in the home folder."""
    base = home().resolve()
    if value in (None, ""):
        desktop = base / "Desktop"
        return desktop if desktop.is_dir() else base
    if not isinstance(value, str) or len(value) > 1024:
        return None
    folder = Path(os.path.expanduser(value.strip()))
    if not folder.is_absolute():
        return None
    folder = folder.resolve()
    if not folder.is_dir() or (folder != base and base not in folder.parents):
        return None
    return folder


def usable(value):
    """(folder, '') or (None, why not) for starting an agent there."""
    folder = launch_folder(value)
    if not folder:
        return None, "Folder must be an existing folder in the server account's home"
    if not seen_by_agents(folder):
        return None, "Agents on this server are sandboxed: they only see ~/Desktop and the folders granted to them"
    return folder, ""
