import io
import json
from pathlib import Path
import tempfile
import unittest
import unittest.mock
from unittest.mock import patch

import agents
import api
import discovery
import places
import sessions
import state


class MemoryConnection:
    def __init__(self, request):
        self.input = io.BytesIO(request)
        self.output = io.BytesIO()

    def makefile(self, *args, **kwargs):
        return self.input

    def sendall(self, data):
        self.output.write(data)


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(state, "STATE", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        agents.reload()
        self.addCleanup(agents.reload)
        p = patch.object(sessions, "SETTLE", ())
        p.start()
        self.addCleanup(p.stop)
        with state.database() as db:
            for role in ("viewer", "operator"):
                db.execute("INSERT INTO accounts VALUES (?,?,?)", (role, role, state.digest(role)))

    def test_database_closes_after_with(self):
        # Leaving it open leaked one file per request until the server hit the open-file limit.
        with state.database() as db:
            db.execute("SELECT 1")
        with self.assertRaises(state.sqlite3.ProgrammingError):
            db.execute("SELECT 1")
        state.setting("probe", "1")
        self.assertEqual(state.setting("probe"), "1")

    def request(self, path, key="", payload=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        method = "POST" if payload is not None else "GET"
        header = f"{method} {path} HTTP/1.1\r\nHost: test\r\nAuthorization: Bearer {key}\r\nContent-Length: {len(body)}\r\n\r\n"
        conn = MemoryConnection(header.encode() + body)
        with patch.object(api.Handler, "log_message"):
            api.Handler(conn, ("test", 0), None)
        head, body = conn.output.getvalue().split(b"\r\n\r\n", 1)
        return int(head.split()[1]), body

    def test_web_and_access(self):
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/icon.svg")[0], 200)
        self.assertEqual(self.request("/?x=1")[0], 200)
        self.assertEqual(self.request("/api/sessions")[0], 401)
        with patch.object(api, "dashboard", return_value={"sessions": []}):
            self.assertEqual(self.request("/api/sessions", "viewer")[0], 200)
        self.assertEqual(self.request("/api/start", "viewer", {"provider": "claude"})[0], 403)

    def test_state_moves_from_agent_manager(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp, "agent-manager"), Path(tmp, "idlebeat")
            with patch.object(state, "STATE", old), patch.object(state, "OLD_STATE", Path(tmp, "none")):
                with state.database() as db:
                    db.execute("INSERT INTO accounts VALUES ('kept','viewer','d')")
            with patch.object(state, "STATE", new), patch.object(state, "OLD_STATE", old):
                with state.database() as db:
                    self.assertEqual(db.execute("SELECT name FROM accounts").fetchall(), [("kept",)])
            self.assertFalse(old.exists())

    def test_lifecycle(self):
        with patch.object(sessions, "tmux") as run, patch.object(agents.base.shutil, "which", return_value="/bin/codex"):
            self.assertEqual(self.request("/api/start", "operator", {"provider": "bash"})[0], 400)
            self.assertEqual(self.request("/api/start", "operator", {"provider": "codex"})[0], 200)
            with state.database() as db:
                name, = db.execute("SELECT name FROM managed").fetchone()
            self.assertEqual(self.request("/api/stop", "operator", {"name": "existing"})[0], 404)
            self.assertEqual(self.request("/api/stop", "operator", {"name": name})[0], 200)
            self.assertEqual(self.request("/api/stop", "operator", {"name": name})[0], 404)
            self.assertEqual([c.args[0] for c in run.call_args_list], ["new-session", "set-option", "kill-session"])
            self.assertEqual(self.request("/api/start", "operator", {"provider": "agy", "cwd": "/etc"})[0], 400)
            self.assertEqual(self.request("/api/start", "operator", {"provider": "agy", "cwd": "relative"})[0], 400)

    def test_launch_folder(self):
        home = places.home().resolve()
        self.assertIn(places.launch_folder(None), (home / "Desktop", home))
        self.assertEqual(places.launch_folder("~"), home)
        self.assertIsNone(places.launch_folder("/"))
        self.assertIsNone(places.launch_folder("~/../.."))
        self.assertIsNone(places.launch_folder(["x"]))
        self.assertEqual(discovery.provider("/home/u/.local/bin/agy", ["agy"]), "agy")

    def test_process_recognition(self):
        self.assertEqual(discovery.provider("/usr/bin/node", ["node", "/npm/@google/gemini-cli/index.js"]), "gemini")
        self.assertEqual(discovery.provider("/home/u/.local/share/claude/versions/2.1.0", []), "claude")
        self.assertIsNone(discovery.provider("/bin/bash", ["bash", "claude"]))
        self.assertIsNone(discovery.provider("/bin/codex", ["codex", "app-server"]))
        rows = [discovery.process(2, 1, "codex", "/work", "", 8),
                discovery.process(3, 2, "codex", "/work", "", 7)]
        self.assertEqual([r["pid"] for r in discovery.inventory(rows)], [3])

    def test_linux_proc_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "uptime").write_text("200.0 300.0")
            proc = root / "42"
            (proc / "fd").mkdir(parents=True)
            (proc / "exe").symlink_to("/usr/bin/codex")
            (proc / "cwd").symlink_to("/work/project")
            (proc / "fd/0").symlink_to("/dev/pts/5")
            (proc / "cmdline").write_bytes(b"codex\0private prompt\0")
            ticks = discovery.os.sysconf("SC_CLK_TCK")
            fields = ["S", "1"] + ["0"] * 17 + [str(100 * ticks), "0", "10"]
            (proc / "stat").write_text("42 (codex) " + " ".join(fields))
            (proc / "comm").write_text("codex\n")
            tmux = root / "1"
            tmux.mkdir()
            (tmux / "stat").write_text("1 (tmux: server) " + " ".join(["S", "0"] + ["0"] * 20))
            (tmux / "comm").write_text("tmux: server\n")
            rows = discovery.linux(root)
            with patch.object(discovery.os, "getpid", return_value=42):
                self.assertEqual(discovery.linux(root), [])   # what Idlebeat runs for itself is not a session
        page = discovery.os.sysconf("SC_PAGE_SIZE")
        self.assertEqual(rows, [discovery.process(42, 1, "codex", "/work/project", "/dev/pts/5", 100, where="", rss=10 * page)])
        self.assertNotIn("private prompt", str(rows))

    def test_mac_scan_limits_output_to_metadata(self):
        uid = discovery.os.getuid()
        def mock_output(command, *args):
            if command.endswith("lsof"):
                return "p42\nfcwd\nn/sample/project"
            if "pid=,args=" in args:
                return ("42 /usr/bin/node /npm/@google/gemini-cli/index.js -p private-prompt\n"
                        "43 /Users/u/.gemini/bin/agy --hub --hub-port=1\n"
                        "7 /System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal")
            return (f"{uid} 42 7 6.5 2048 ttys001 01:10 /usr/bin/node\n"
                    f"{uid} 43 1 0.0 100 ?? 01:00 /Users/u/.gemini/bin/agy\n"
                    f"{uid} 7 1 0.0 100 ?? 01:00 /System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal")
        with patch.object(discovery, "output", side_effect=mock_output):
            rows = discovery.mac()
            with patch.object(discovery.os, "getpid", return_value=7):
                self.assertEqual(discovery.mac(), [])
        self.assertEqual(len(rows), 1)  # the agy IDE hub is not a session
        r = rows[0]
        self.assertEqual((r["provider"], r["age"], r["cwd"], r["mode"], r["where"], r["active"], r["rss"]),
                         ("gemini", 70, "/sample/project", "headless", "Terminal", True, 2048 * 1024))
        self.assertNotIn("private-prompt", str(rows))

    def test_modes_and_hosts(self):
        self.assertEqual(discovery.mode("claude", ["claude", "-p", "x"]), "headless")
        self.assertEqual(discovery.mode("claude", ["claude", "--output-format", "stream-json", "--input-format", "stream-json"]), "ide")
        self.assertEqual(discovery.mode("claude", ["claude", "--resume", "abc"]), "interactive")
        self.assertEqual(discovery.mode("codex", ["node", "/x/bin/codex", "exec", "hi"]), "headless")
        self.assertEqual(discovery.mode("codex", ["codex", "resume"]), "interactive")
        self.assertEqual(discovery.mac_app("/Applications/Antigravity IDE.app/Contents/Frameworks/Helper (Plugin).app/Contents/MacOS/H"), "Antigravity IDE")
        self.assertEqual(discovery.mac_app("/bin/zsh"), "")
        self.assertEqual(discovery.provider("/Users/u/Library/Application Support/Claude/claude-code/a/claude.app/Contents/MacOS/claude", ["claude"]), "claude")
        self.assertIsNone(discovery.provider("/Applications/Claude.app/Contents/MacOS/Claude", ["Claude"]))
        self.assertIsNone(discovery.provider("/home/u/.local/bin/agy", ["agy", "--hub", "--hub-port=5"]))

    def test_dashboard_forgets_ended_sessions(self):
        with state.database() as db:
            db.execute("INSERT INTO managed VALUES ('claude-aaaaaa')")
            db.execute("INSERT INTO managed VALUES ('claude-bbbbbb')")
        done = unittest.mock.Mock(returncode=0, stdout="/dev/pts/2\tclaude-bbbbbb\n")
        rows = [discovery.process(5, 1, "claude", "/w", "/dev/pts/2", 3)]
        with patch.object(sessions, "inventory", return_value=rows), patch.object(sessions, "linux"), \
             patch.object(sessions.subprocess, "run", return_value=done):
            out = api.dashboard(("me", "operator"))
        self.assertEqual((out["sessions"][0]["tmux"], out["sessions"][0]["managed"], out["sessions"][0]["where"]), ("claude-bbbbbb", True, "tmux"))
        with state.database() as db:
            self.assertEqual([r[0] for r in db.execute("SELECT name FROM managed")], ["claude-bbbbbb"])


if __name__ == "__main__":
    unittest.main()
