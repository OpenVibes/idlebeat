"""Live OS process inventory. Only metadata leaves the scanner: never prompts or other arguments."""
import os
import subprocess
import time
from pathlib import Path

import agents

ACTIVE_CPU = 5.0  # percent, summed over the agent and its child processes

# Process names (Linux comm) of where a session lives, checked from the agent upwards.
LINUX_HOSTS = {"sshd": "SSH", "sshd-session": "SSH", "gnome-terminal-": "Terminal", "kgx": "Console",
               "ptyxis": "Ptyxis", "ptyxis-agent": "Ptyxis", "konsole": "Konsole", "alacritty": "Alacritty",
               "kitty": "kitty", "wezterm-gui": "WezTerm", "xterm": "xterm", "tilix": "Tilix",
               "code": "VS Code", "cursor": "Cursor", "antigravity": "Antigravity", "windsurf": "Windsurf",
               "zed": "Zed", "zed-editor": "Zed"}


def provider(executable, argv):
    """The id of the agent a process is a session of, or None."""
    agent = agents.owner(executable, argv)
    return agent.id if agent else None


def mode(tool, argv):
    """'headless' for one-shot runs (claude -p, codex exec), 'ide' for editor integrations, else 'interactive'.
    Only the flags are looked at, never their values."""
    args = argv[1:]
    if args and (Path(args[0]).name == tool or args[0].endswith(".js")):
        args = args[1:]  # node <script> ...
    agent = agents.get(tool)
    return agent.mode(args) if agent else "interactive"


def named(tool, argv):
    """The conversation the command line names, '' when it names none."""
    agent = agents.get(tool)
    return agent.named(argv[1:]) if agent else ""


def told(tool, argv):
    """The model and effort the command line asks for."""
    agent = agents.get(tool)
    return agent.told(argv[1:]) if agent else {}


def process(pid, parent, tool, cwd, terminal, age, sandboxed=False, where="", how="interactive", cpu=0.0, rss=0, above=(), parents=(), named="", told=None):
    return dict(pid=pid, parent=parent, provider=tool, cwd=cwd, terminal=terminal, age=age, sandboxed=sandboxed,
                where=where, mode=how, cpu=round(cpu, 1), rss=rss, active=cpu >= ACTIVE_CPU, above=list(above), parents=list(parents), named=named, told=told or {})


def ancestors(procs, pid, wanted=None):
    """The processes above this one, nearest first; those in `wanted` are the agents that started an agent."""
    out, seen = [], 0
    pid = procs[pid][0] if pid in procs else 0
    while pid in procs and pid > 1 and seen < 60:
        if wanted is None or pid in wanted:
            out.append(pid)
        pid, seen = procs[pid][0], seen + 1
    return out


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


def ours(procs, pid):
    """Is this a process Idlebeat runs for itself (asking a CLI for its models, writing a brief), not a session?
    Sessions it starts aren't below it: they belong to tmux, or to Terminal on a Mac."""
    seen = 0
    while pid in procs and pid > 1 and seen < 40:
        if pid == os.getpid():
            return True
        pid, seen = procs[pid][0], seen + 1
    return False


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
                               age=max(0, int(uptime - int(stat[19]) / ticks)), mode=mode(tool, args), named=named(tool, args), told=told(tool, args),
                               rss=int(stat[21]) * page,
                               sandboxed=bool(own) and namespace(entry / "ns/mnt") not in (None, own)))
        except (OSError, ValueError, IndexError):
            continue

    agents = [a for a in agents if not ours(procs, a["pid"])]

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
    rows, known = [], {a["pid"] for a in agents}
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
                            linux_host(procs, a["parent"]), a["mode"], usage[pid], a["rss"], ancestors(procs, pid, known),
                            ancestors(procs, pid), a["named"], a["told"]))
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
        if not tool or ours(procs, pid):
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
                              mac_host(procs, ppid), mode(tool, args), cpu, rss, named=named(tool, args), told=told(tool, args)))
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
        known = {a["pid"] for a in agents}
        for a in agents:
            a["cwd"], a["above"] = cwd.get(a["pid"], ""), ancestors(procs, a["pid"], known)
    return agents


def inventory(rows):
    # The npm Codex launcher and its native child represent one session.
    wrappers = {(r["parent"], r["provider"]) for r in rows}
    return sorted((r for r in rows if (r["pid"], r["provider"]) not in wrappers),
                  key=lambda r: r["age"])
