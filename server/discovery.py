"""Live OS process inventory. Only metadata leaves the scanner: never prompts or other arguments."""
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

TOOLS = ("claude", "codex", "gemini", "agy")
ACTIVE_CPU = 5.0  # percent, summed over the agent and its child processes

# Flags that mean a one-shot, non-interactive run (only the flag is looked at, never its value).
HEADLESS = {"claude": {"-p", "--print"}, "gemini": {"-p", "--prompt"}, "agy": {"-p", "--print"},
            "codex": {"exec", "e"}}

# Process names (Linux comm) of where a session lives, checked from the agent upwards.
LINUX_HOSTS = {"sshd": "SSH", "sshd-session": "SSH", "gnome-terminal-": "Terminal", "kgx": "Console",
               "ptyxis": "Ptyxis", "ptyxis-agent": "Ptyxis", "konsole": "Konsole", "alacritty": "Alacritty",
               "kitty": "kitty", "wezterm-gui": "WezTerm", "xterm": "xterm", "tilix": "Tilix",
               "code": "VS Code", "cursor": "Cursor", "antigravity": "Antigravity", "windsurf": "Windsurf",
               "zed": "Zed", "zed-editor": "Zed"}


def provider(executable, argv):
    name = Path(executable).name.lower()
    if ".app/Contents/MacOS/" in executable:
        # The Claude desktop app runs Claude Code from its own claude.app bundle: that is a real session.
        if not (name == "claude" and "/claude.app/Contents/MacOS/" in executable):
            return None
    if name == "codex" and len(argv) > 1 and argv[1] in ("app-server", "mcp-server", "login", "completion"):
        return None
    if name == "agy" and any(a == "--hub" or a.startswith("--hub-") for a in argv[1:]):
        return None  # the IDE's background hub, not a session
    if name in TOOLS:
        return name
    if "/claude/versions/" in executable and re.fullmatch(r"[\d.]+", name):
        return "claude"
    if name in ("node", "bun", "nodejs") and argv and argv[0] in TOOLS:
        return argv[0]
    if name in ("node", "bun", "nodejs") and len(argv) > 1:
        script = argv[1]
        if Path(script).name in TOOLS:
            return Path(script).name
        for marker, tool in [("@google/gemini-cli/", "gemini"), ("@openai/codex/", "codex"),
                             ("@anthropic-ai/claude-code/", "claude")]:
            if marker in script:
                return tool
    return None


def mode(tool, argv):
    """'headless' for one-shot runs (claude -p, codex exec), 'ide' for editor integrations, else 'interactive'."""
    args = argv[1:]
    if args and Path(args[0]).name in TOOLS or (args and args[0].endswith(".js")):
        args = args[1:]  # node <script> ...
    flags = set(args)
    if tool == "codex":
        if args and args[0] in HEADLESS["codex"]:
            return "headless"
    elif flags & HEADLESS.get(tool, set()):
        return "headless"
    if "--input-format" in flags or "--ide" in flags or any(a.startswith("--input-format=") for a in args):
        return "ide"
    return "interactive"


def process(pid, parent, tool, cwd, terminal, age, sandboxed=False, where="", how="interactive", cpu=0.0, rss=0):
    return dict(pid=pid, parent=parent, provider=tool, cwd=cwd, terminal=terminal, age=age, sandboxed=sandboxed,
                where=where, mode=how, cpu=round(cpu, 1), rss=rss, active=cpu >= ACTIVE_CPU)


def namespace(path):
    try:
        return os.readlink(path)
    except OSError:
        return None


def subtree(children, pid):
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        out.append(p)
        todo.extend(children.get(p, ()))
    return out


_samples = {}  # pid -> (starttime, cpu ticks, wall clock): CPU use between two dashboard refreshes


def _stat(root, pid):
    fields = (root / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
    return fields  # [state, ppid, ..., utime=11, stime=12, ..., starttime=19, vsize=20, rss=21]


def linux(root=Path("/proc")):
    uptime = float((root / "uptime").read_text().split()[0])
    ticks = os.sysconf("SC_CLK_TCK")
    page = os.sysconf("SC_PAGE_SIZE")
    uid = os.getuid()
    own = namespace(root / "self/ns/mnt")  # a different mount namespace = running inside agent-jail
    procs, children, agents = {}, {}, []
    for entry in root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = _stat(root, entry.name)
            pid, ppid = int(entry.name), int(stat[1])
            comm = (entry / "comm").read_text().strip() if (entry / "comm").exists() else ""
            procs[pid] = (ppid, comm, int(stat[11]) + int(stat[12]), int(stat[19]))
            children.setdefault(ppid, []).append(pid)
            if entry.stat().st_uid != uid:
                continue
            args = (entry / "cmdline").read_bytes().decode(errors="replace").split("\0")
            exe = os.readlink(entry / "exe")
            tool = provider(exe, args)
            if not tool:
                continue
            try:
                terminal = os.readlink(entry / "fd/0")
            except OSError:
                terminal = ""
            agents.append(dict(pid=pid, parent=ppid, tool=tool, cwd=os.readlink(entry / "cwd"),
                               terminal=terminal if terminal.startswith("/dev/pts/") else "",
                               age=max(0, int(uptime - int(stat[19]) / ticks)), mode=mode(tool, args),
                               rss=int(stat[21]) * page,
                               sandboxed=bool(own) and namespace(entry / "ns/mnt") not in (None, own)))
        except (OSError, ValueError, IndexError):
            continue

    def cpu_ticks(pids):
        return sum(procs[p][2] for p in pids if p in procs)

    now = time.monotonic()
    usage = {}
    fresh = [a for a in agents if _samples.get(a["pid"], (None,))[0] != procs[a["pid"]][3]]
    if fresh and root == Path("/proc"):
        # No earlier sample for these: measure a short window now.
        first = {a["pid"]: cpu_ticks(subtree(children, a["pid"])) for a in fresh}
        time.sleep(0.25)
        for a in fresh:
            total = 0
            for p in subtree(children, a["pid"]):
                try:
                    stat = _stat(root, p)
                    total += int(stat[11]) + int(stat[12])
                except (OSError, ValueError, IndexError):
                    pass
            usage[a["pid"]] = max(0, total - first[a["pid"]]) / ticks / 0.25 * 100
    rows = []
    for a in agents:
        pid = a["pid"]
        total = cpu_ticks(subtree(children, pid))
        start = procs[pid][3]
        if pid not in usage:
            prev = _samples.get(pid)
            if prev and prev[0] == start and now > prev[2]:
                usage[pid] = max(0, total - prev[1]) / ticks / (now - prev[2]) * 100
            else:
                usage[pid] = 0.0
        _samples[pid] = (start, total, now)
        rows.append(process(pid, a["parent"], a["tool"], a["cwd"], a["terminal"], a["age"], a["sandboxed"],
                            linux_host(procs, a["parent"]), a["mode"], usage[pid], a["rss"]))
    for gone in set(_samples) - {a["pid"] for a in agents}:
        del _samples[gone]
    return rows


def linux_host(procs, pid):
    seen = 0
    while pid in procs and pid > 1 and seen < 40:
        ppid, comm, _, _ = procs[pid]
        if comm.startswith("tmux"):
            return "tmux"
        if comm in LINUX_HOSTS:
            return LINUX_HOSTS[comm]
        if comm == "systemd":
            break
        pid, seen = ppid, seen + 1
    return ""


def output(*args):
    return subprocess.check_output(args, text=True, errors="replace", timeout=8).strip()


def mac_app(path):
    """'/Applications/Antigravity IDE.app/Contents/...' -> 'Antigravity IDE' (the outermost bundle)."""
    if ".app/" not in path + "/":
        return ""
    return (path + "/").split(".app/", 1)[0].rsplit("/", 1)[-1]


def mac_host(procs, pid):
    seen = 0
    while pid in procs and pid > 1 and seen < 40:
        ppid, exe = procs[pid][0], procs[pid][1]
        name = Path(exe).name
        if name in ("sshd", "sshd-session"):
            return "SSH"
        if name.startswith("tmux"):
            return "tmux"
        app = mac_app(exe)
        if app:
            return {"Code": "VS Code", "Visual Studio Code": "VS Code"}.get(app, app)
        pid, seen = ppid, seen + 1
    return ""


def mac():
    uid = os.getuid()
    procs, children = {}, {}
    for line in output("/bin/ps", "-axwwo", "uid=,pid=,ppid=,%cpu=,rss=,tty=,etime=,comm=").splitlines():
        fields = line.split(None, 7)
        if len(fields) != 8:
            continue
        owner, pid, ppid, cpu, rss, tty, elapsed, exe = fields
        try:
            procs[int(pid)] = (int(ppid), exe, float(cpu.replace(",", ".")), int(rss) * 1024, tty, elapsed, int(owner))
        except ValueError:
            continue
        children.setdefault(int(ppid), []).append(int(pid))
    argv = {}
    for line in output("/bin/ps", "-axwwo", "pid=,args=").splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit():
            argv[int(pid)] = command
    agents = []
    for pid, (ppid, exe, _, rss, tty, elapsed, owner) in procs.items():
        if owner != uid:
            continue
        command = argv.get(pid, "")
        args = [exe, *command[len(exe):].split()] if command.startswith(exe) else command.split()
        if not args:
            args = [exe]
        tool = provider(exe, args)
        if not tool:
            continue
        age = 0
        try:
            for field in elapsed.replace("-", ":").split(":")[-3:]:
                age = age * 60 + int(field)
            if "-" in elapsed:
                age += int(elapsed.split("-")[0]) * 86400
        except ValueError:
            pass
        cpu = sum(procs[p][2] for p in subtree(children, pid) if p in procs)
        agents.append(process(pid, ppid, tool, "", tty if tty not in ("??", "-") else "", age, False,
                              mac_host(procs, ppid), mode(tool, args), cpu, rss))
    if agents:
        try:
            listing = output("/usr/sbin/lsof", "-a", "-d", "cwd", "-p", ",".join(str(a["pid"]) for a in agents), "-Fpn")
        except subprocess.SubprocessError:
            listing = ""
        cwd, current = {}, None
        for line in listing.splitlines():
            if line.startswith("p"):
                current = int(line[1:])
            elif line.startswith("n") and current is not None:
                cwd[current] = line[1:]
        for a in agents:
            a["cwd"] = cwd.get(a["pid"], "")
    return agents


def inventory(rows):
    # The npm Codex launcher and its native child represent one session.
    wrappers = {(r["parent"], r["provider"]) for r in rows}
    return sorted((r for r in rows if (r["pid"], r["provider"]) not in wrappers),
                  key=lambda r: r["age"])


def installed():
    return [t for t in TOOLS if any(os.access(os.path.join(d, t), os.X_OK)
                                    for d in os.environ.get("PATH", "").split(os.pathsep) if d)]


if __name__ == "__main__":
    import json
    home = str(Path.home())
    rows = inventory(mac() if sys.platform == "darwin" else linux())
    try:
        import conversation   # the newest prompt and running subagents of each session (bundled with the Mac app)
        for row in rows:
            row.update(conversation.glance(row))
            if row.get("provider") == "claude":   # Claude Code's own busy / idle / waiting
                status = (conversation.claude_state(row) or {}).get("status")
                if status:
                    row["status"] = status
    except ImportError:
        pass
    print(json.dumps(dict(host=socket.gethostname().split(".")[0], account="", role="local", home=home,
                          os="macos" if sys.platform == "darwin" else "linux", sessions=rows)))
