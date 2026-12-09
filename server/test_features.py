"""Conversations, hand-over, files from agents (MCP) and the links that download them."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import conversation
import manager
import test_manager


def jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


class FakeHome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        p = patch.object(conversation, "home", return_value=self.home)
        p.start()
        self.addCleanup(p.stop)
        self.row = dict(pid=4242, provider="claude", cwd=str(self.home / "Desktop/app"), age=600)


class ClaudeTest(FakeHome):
    def write_session(self):
        (self.home / ".claude/sessions").mkdir(parents=True)
        (self.home / ".claude/sessions/4242.json").write_text(json.dumps(dict(pid=4242, sessionId="11111111-aaaa", status="busy", name="fix-login")))
        path = self.home / ".claude/projects/-x-Desktop-app/11111111-aaaa.jsonl"
        jsonl(path, [
            dict(type="user", message=dict(role="user", content="<system-reminder>ignore me</system-reminder>Fix the login bug"), timestamp="2026-12-09T10:00:00Z"),
            dict(type="user", isMeta=True, message=dict(role="user", content="Caveat: generated")),
            dict(type="assistant", message=dict(role="assistant", content=[
                dict(type="text", text="Looking at auth.py."),
                dict(type="tool_use", id="t1", name="Read", input=dict(file_path="/x/auth.py")),
                dict(type="tool_use", id="t2", name="Agent", input=dict(description="Write tests", subagent_type="general-purpose", prompt="Add tests", run_in_background=True))])),
            dict(type="user", message=dict(role="user", content=[dict(type="tool_result", tool_use_id="t2", content="launched")]),
                 toolUseResult=dict(agentId="abc123", isAsync=True, status="async_launched")),
            dict(type="attachment", attachment=dict(type="queued_command", prompt=[dict(type="text", text="<ide_opened_file>x</ide_opened_file>"), dict(type="text", text="also check signup")])),
            dict(type="user", isSidechain=True, message=dict(role="user", content="subagent chatter")),
            dict(type="assistant", isApiErrorMessage=True, message=dict(role="assistant", model="<synthetic>", content=[dict(type="text", text="You've hit your limit · resets 4pm")])),
            dict(type="last-prompt", lastPrompt="Fix the login bug"),
        ])
        sub = path.with_suffix("") / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-abc123.meta.json").write_text(json.dumps(dict(description="Write tests", agentType="general-purpose", toolUseId="t2", finished=False)))
        jsonl(sub / "agent-abc123.jsonl", [
            dict(type="user", isSidechain=True, message=dict(role="user", content="Add tests")),
            dict(type="assistant", isSidechain=True, message=dict(role="assistant", content=[dict(type="text", text="Tests added.")]))])
        return path

    def test_reads_prompts_replies_tools_subagents_and_limit(self):
        self.write_session()
        c = conversation.read(self.row)
        self.assertEqual((c["session"], c["status"], c["title"]), ("11111111-aaaa", "busy", "fix-login"))
        roles = [(m["role"], m["text"]) for m in c["messages"]]
        self.assertEqual(roles[0], ("user", "Fix the login bug"))
        self.assertIn(("agent", "Looking at auth.py."), roles)
        self.assertIn(("tool", "Read: /x/auth.py"), roles)
        self.assertIn(("user", "also check signup"), roles)
        self.assertNotIn("subagent chatter", json.dumps(roles))
        self.assertEqual(c["limit"], "You've hit your limit · resets 4pm")
        self.assertEqual([(s["id"], s["status"], s["description"]) for s in c["subagents"]], [("abc123", "running", "Write tests")])
        sub = conversation.read(self.row, "abc123")
        self.assertEqual([m["text"] for m in sub["messages"]], ["Add tests", "Tests added."])
        with self.assertRaises(KeyError):
            conversation.read(self.row, "../../etc")
        g = conversation.glance(self.row)
        self.assertEqual((g["prompt"], g["subagents"]), ("also check signup", 1))
        md = conversation.markdown(self.row, c)
        self.assertIn("## User", md)
        self.assertIn("Fix the login bug", md)

    def test_compaction_summary_is_not_a_prompt(self):
        path = self.write_session()
        with path.open("a") as f:
            f.write(json.dumps(dict(type="user", isCompactSummary=True, isVisibleInTranscriptOnly=True,
                                    message=dict(role="user", content="This session is being continued from a previous conversation"))) + "\n")
        self.assertEqual(conversation.glance(self.row)["prompt"], "also check signup")

    def test_fork_shows_its_source_until_it_writes(self):
        self.write_session()
        (self.home / ".claude/sessions/4242.json").write_text(json.dumps(dict(pid=4242, sessionId="22222222-bbbb")))
        empty = conversation.read(self.row)
        self.assertEqual(empty["messages"], [])
        forked = conversation.read(self.row, fork_of="11111111-aaaa")
        self.assertEqual(forked["messages"][-1]["role"], "note")
        self.assertIn("Forked", forked["messages"][-1]["text"])

    def test_handoff_notes_are_git_ignored(self):
        self.write_session()
        Path(self.row["cwd"]).mkdir(parents=True)
        file = conversation.handoff_file(self.row, conversation.read(self.row))
        self.assertEqual(file.parent.name, ".idlebeat")
        self.assertIn("*", (file.parent / ".gitignore").read_text())
        prompt = conversation.handoff_prompt("Claude Code", ".idlebeat/" + file.name, "limit hit", "tests fail")
        self.assertIn(file.name, prompt)
        self.assertTrue(prompt.endswith("tests fail"))


class CodexTest(FakeHome):
    def test_rollout(self):
        day = self.home / ".codex/sessions/2026/12/09"
        f = day / "rollout-2026-12-09T10-00-00-xyz.jsonl"
        row = dict(self.row, provider="codex")
        jsonl(f, [
            dict(type="session_meta", payload=dict(id="xyz", cwd=row["cwd"])),
            dict(type="response_item", payload=dict(type="message", role="user", content=[dict(type="input_text", text="# AGENTS.md instructions")])),
            dict(type="response_item", payload=dict(type="message", role="user", content=[dict(type="input_text", text="Port it to Rust")])),
            dict(type="response_item", payload=dict(type="function_call", name="shell", arguments=json.dumps(dict(command=["cargo", "init"])))),
            dict(type="response_item", payload=dict(type="message", role="assistant", content=[dict(type="output_text", text="Started.")])),
            dict(type="event_msg", payload=dict(type="error", message="You've hit your usage limit. Try again at 4:10 PM."))])
        with patch.object(conversation, "open_files", return_value=[str(f)]):
            c = conversation.read(row)
            self.assertEqual(conversation.glance(row)["prompt"], "Port it to Rust")
        self.assertEqual(c["session"], "xyz")
        self.assertEqual([m["role"] for m in c["messages"]], ["user", "tool", "agent", "note"])
        self.assertEqual(c["messages"][1]["text"], "shell: cargo init")
        self.assertTrue(c["limit"])
        self.assertTrue(c["can_fork"])


class FeatureServerTest(test_manager.ServerTest):
    def test_conversation_needs_an_operator_and_send_needs_tmux(self):
        row = dict(pid=7, provider="claude", cwd="/w", tmux="", managed=False, where="Terminal")
        with patch.object(manager, "find", return_value=row), patch.object(manager, "tmux") as run:
            self.assertEqual(self.request("/api/conversation?pid=7", "viewer")[0], 403)
            with patch.object(manager.conversation, "read", return_value={"messages": []}):
                self.assertEqual(self.request("/api/conversation?pid=7", "operator")[0], 200)
            self.assertEqual(self.request("/api/send", "operator", {"pid": 7, "text": "hi"})[0], 409)
            self.assertEqual(self.request("/api/screen?pid=7", "operator")[0], 409)
            row["tmux"] = "claude-aaaaaa"
            self.assertEqual(self.request("/api/send", "operator", {"pid": 7, "text": "hi"})[0], 200)
            self.assertEqual(self.request("/api/keys", "operator", {"pid": 7, "key": "rm -rf"})[0], 400)
            self.assertEqual(self.request("/api/keys", "operator", {"pid": 7, "key": "esc"})[0], 200)
            targets = {c.args[c.args.index("-t") + 1] for c in run.call_args_list if "-t" in c.args}
            self.assertEqual(targets, {"=claude-aaaaaa:"})
        with patch.object(manager, "find", return_value=None):
            self.assertEqual(self.request("/api/send", "operator", {"pid": 8, "text": "hi"})[0], 404)

    def test_mcp_and_inbox(self):
        with manager.database() as db:
            db.execute("INSERT INTO accounts VALUES ('agents','agent',?)", (manager.digest("agent"),))
        status, body = self.request("/mcp", "agent", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
        self.assertEqual((status, json.loads(body)["result"]["serverInfo"]["name"]), (200, "idlebeat"))
        self.assertEqual(self.request("/mcp", "agent", {"jsonrpc": "2.0", "method": "notifications/initialized"})[0], 202)
        names = [t["name"] for t in json.loads(self.request("/mcp", "agent", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[1])["result"]["tools"]]
        self.assertEqual(names, ["send_file", "send_note"])
        self.assertEqual(self.request("/mcp", "viewer", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[0], 403)
        self.assertEqual(self.request("/api/sessions", "agent")[0], 401)   # an agent key can't read the dashboard
        call = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "send_note", "arguments": {"text": "Build finished"}}}
        self.assertNotIn("isError", json.loads(self.request("/mcp", "agent", call)[1])["result"])
        items = json.loads(self.request("/api/inbox", "operator")[1])["items"]
        self.assertEqual((items[0]["kind"], items[0]["note"], items[0]["sender"]), ("note", "Build finished", "agents"))
        self.assertEqual(self.request("/api/inbox/seen", "operator", {})[0], 200)

    def test_sendable_paths_and_signed_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / "Desktop").mkdir()
            (home / "Desktop/report.txt").write_text("hello")
            (home / ".ssh").mkdir()
            (home / ".ssh/id").write_text("secret")
            (home / "Storage").mkdir()
            (home / "Storage/x.txt").write_text("x")
            with patch.object(manager.Path, "home", return_value=home):
                self.assertEqual(manager.sendable(str(home / "Desktop/report.txt")), home / "Desktop/report.txt")
                for bad in (str(home / ".ssh/id"), str(home / ".ssh/missing"), "/etc/hosts", "Desktop/report.txt",
                            str(home / "Desktop/../.ssh/id")):
                    with self.assertRaises(ValueError, msg=bad):
                        manager.sendable(bad)
                (home / ".local/share/agent-jail").mkdir(parents=True)   # with agent-jail: only what agents can see
                with self.assertRaises(ValueError):
                    manager.sendable(str(home / "Storage/x.txt"))
                os.symlink(home / ".ssh/id", home / "Desktop/link")
                with self.assertRaises(ValueError):
                    manager.sendable(str(home / "Desktop/link"))
                ident, name, size = manager.store(home / "Desktop/report.txt", "the report", "agents")
                self.assertEqual((name, size), ("report.txt", 5))
        url = manager.link("file", ident, name)
        status, body = self.request(url)
        self.assertEqual((status, body), (200, b"hello"))
        expired = url.split("/")
        expired[4] = str(int(time.time()) - 5)
        self.assertEqual(self.request("/".join(expired))[0], 403)
        forged = url.replace(url.split("/")[5], "0" * 32)
        self.assertEqual(self.request(forged)[0], 403)


if __name__ == "__main__":
    unittest.main()
