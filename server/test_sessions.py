"""Continuing, switching and compacting sessions, and the API routes for them."""
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
from unittest.mock import patch

import agents
import api
import compact
import conversation
import events
import history
import inbox
import launch
import sessions
import state
import test_agents
import test_manager
import transcript
from agents.claude import Claude
from agents.codex import Codex
from agents.opencode import OpenCode
from launch import Refused

KEY = "claude:11111111-aaaa"


class Base(test_agents.Base):
    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(Refused) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception.why

    def running(self, **extra):
        """A running Claude session on the conversation written by self.claude()."""
        (self.home / ".claude/sessions").mkdir(parents=True, exist_ok=True)
        (self.home / ".claude/sessions/42.json").write_text(json.dumps(dict(pid=42, sessionId="11111111-aaaa", status=extra.pop("status", "idle"))))
        p = patch("sys.platform", "darwin")   # match sessions by pid, not by their start time
        p.start()
        self.addCleanup(p.stop)
        return dict(dict(pid=42, provider="claude", cwd=self.cwd, age=60, tmux="claude-1", managed=True, terminal="", active=False), **extra)


class SandboxTest(Base):
    """In a sandbox with its own process numbers all sessions write the same ~/.claude/sessions/2.json."""

    def write(self, session, start):
        (self.home / ".claude/sessions").mkdir(parents=True, exist_ok=True)
        (self.home / ".claude/sessions/2.json").write_text(json.dumps(dict(pid=2, sessionId=session, procStart=start, status="busy")))

    def talk(self, session, at, entrypoint):
        folder = self.home / ".claude/projects" / "-work"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(at))
        (folder / (session + ".jsonl")).write_text(json.dumps(dict(type="user", cwd="/work", entrypoint=entrypoint, timestamp=stamp, message=dict(role="user", content=session))) + "\n")

    def proc(self, pid, age, mode="headless", **more):
        return dict(dict(pid=pid, provider="claude", cwd="/work", age=age, mode=mode), **more)

    def test_they_are_told_apart(self):
        claude, now = agents.get("claude"), time.time()
        with patch("sys.platform", "linux"), patch.object(transcript, "proc_start", side_effect=lambda pid: str(pid * 10)):
            self.write("aaaaaaaa-1", "10")
            self.assertEqual(claude.locate(self.proc(1, 50, "interactive")).session, "aaaaaaaa-1")
            self.write("bbbbbbbb-2", "20")   # another one overwrites it
            self.assertEqual(claude.locate(self.proc(1, 50, "interactive")).session, "aaaaaaaa-1")
            self.assertIsNone(claude.status(self.proc(1, 50, "interactive")))
            self.assertEqual(claude.status(self.proc(2, 50)), "busy")
            # Never seen in the file: its command line, else the transcript that began when it did.
            self.assertEqual(claude.locate(self.proc(3, 50, named="cccccccc-3")).session, "cccccccc-3")
            self.talk("dddddddd-4", now - 40, "sdk-cli")
            self.talk("eeeeeeee-5", now - 10, "sdk-cli")
            self.talk("ffffffff-6", now - 30, "cli")
            self.assertEqual([claude.locate(self.proc(p, age)).session for p, age in ((4, 41), (5, 11))], ["dddddddd-4", "eeeeeeee-5"])
            self.assertEqual(claude.locate(self.proc(6, 90, "interactive")).session, "ffffffff-6")

    def test_command_lines(self):
        named = agents.get("claude").named
        self.assertEqual(named(["-p", "--session-id", "aaaaaaaa-1"]), "aaaaaaaa-1")
        self.assertEqual(named(["--resume=bbbbbbbb-2"]), "bbbbbbbb-2")
        self.assertEqual(named(["--resume", "bbbbbbbb-2", "--fork-session"]), "")
        self.assertEqual(named(["--resume"]), "")


class OnwardTest(Base):
    def setUp(self):
        super().setUp()
        self.claude()

    def test_fresh(self):
        plan = launch.fresh(dict(provider="claude", cwd=self.cwd, prompt=" go ", model="opus", effort="high"))
        self.assertEqual((plan.agent.id, str(plan.folder), plan.prompt, plan.model, plan.effort), ("claude", self.cwd, "go", "opus", "high"))
        for bad in (dict(provider="vim"), dict(provider=["claude"]), dict(provider="claude", model="--evil"), dict(provider="claude", effort="LOW"),
                    dict(provider="claude", cwd="/etc"), dict(provider="claude", cwd=7), dict(provider="claude", prompt=["x"]), dict(provider="claude", prompt="x" * 100001)):
            self.refused(400, launch.fresh, bad)

    def test_resume_an_older_session(self):
        plan = launch.onward(dict(key=KEY, provider="claude", mode="resume", model="sonnet"), [])
        self.assertEqual((plan.resume, plan.fork, plan.model, str(plan.folder)), ("11111111-aaaa", False, "sonnet", self.cwd))
        self.refused(400, launch.onward, dict(key=KEY, provider="codex", mode="resume"), [])
        self.refused(404, launch.onward, dict(key="claude:no-such-thing", provider="claude", mode="resume"), [])
        self.refused(404, launch.onward, dict(provider="claude", mode="resume"), [])
        self.refused(400, launch.onward, dict(key=KEY, provider="claude", mode="teleport"), [])

    def test_an_open_session_is_not_opened_twice(self):
        row = self.running()
        self.assertEqual(launch.live([row]), {KEY: 42})
        self.refused(409, launch.onward, dict(key=KEY, provider="claude", mode="resume"), [row])
        plan = launch.onward(dict(pid=42, provider="claude", mode="fork"), [row])
        self.assertEqual((plan.resume, plan.fork), ("11111111-aaaa", True))

    def test_hand_over_carries_everything(self):
        path = self.home / ".claude/projects/-x/11111111-aaaa.jsonl"
        with open(path, "a") as f:
            for i in range(conversation.MAX_MESSAGES + 50):
                f.write(json.dumps(dict(type="user", message=dict(role="user", content="request %d" % i))) + "\n")
        plan = launch.onward(dict(key=KEY, provider="codex", note="carry on"), [])
        text = Path(plan.file).read_text()
        self.assertIn("Fix the login bug", text)      # the first one
        self.assertIn("request 449", text)            # and the last one
        self.assertIn(".idlebeat/handoff-claude-", plan.prompt)
        self.assertTrue(plan.prompt.endswith("carry on"))
        self.assertEqual((Path(self.cwd) / ".idlebeat/.gitignore").read_text().splitlines()[-1], "*")

    def test_nothing_said_yet(self):
        row = self.running()
        (self.home / ".claude/projects/-x/11111111-aaaa.jsonl").unlink()
        self.refused(409, launch.onward, dict(pid=42, provider="codex"), [row])


class RunningTest(Base):
    """Starting and switching, with tmux made up."""

    def setUp(self):
        super().setUp()
        self.calls = []
        self.screens = [""]
        for p in (patch.object(sessions, "tmux", side_effect=self.tmux), patch.object(sessions, "SETTLE", (0,)), patch.object(sessions.time, "sleep"),
                  patch.object(sessions.subprocess, "run"), patch.object(sessions, "rows", side_effect=lambda: self.rows)):
            p.start()
            self.addCleanup(p.stop)
        self.rows, self.dead = [], "0"

    def tmux(self, *args):
        self.calls.append(args)
        if args[0] == "display-message":
            return self.dead
        if args[0] == "capture-pane":
            return self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]
        return ""

    def test_start_remembers_what_it_started(self):
        name = sessions.start(launch.fresh(dict(provider="claude", cwd=self.cwd, prompt="do it", model="opus", effort="low")))
        new = self.calls[0]
        self.assertEqual(new[:3], ("new-session", "-d", "-s"))
        self.assertIn("/usr/bin/claude --model opus --effort low 'do it'", new)
        run = state.run(name)
        self.assertEqual((run["agent"], run["model"], run["effort"], run["title"], run["cwd"]), ("claude", "opus", "low", "do it", self.cwd))

    def test_a_cli_that_falls_over_says_why(self):
        self.dead, self.screens = "1", ["\nPlease sign in first\nPane is dead (status 1)\n"]
        why = self.refused(409, sessions.start, launch.fresh(dict(provider="claude", cwd=self.cwd)))
        self.assertIn("Please sign in first", why)
        self.assertNotIn("Pane is dead", why)
        self.assertEqual(self.calls[-1][0], "kill-session")

    def test_switch_reopens_the_same_conversation(self):
        self.claude()
        row = self.running()
        self.rows = [row]
        with state.database() as db:
            state.note_run(db, "claude-1", "claude", self.cwd, title="Fix the login bug")
        sessions.restart(row, "sonnet", "max")
        self.assertEqual(self.calls[0][:2], ("respawn-pane", "-k"))
        self.assertIn("/usr/bin/claude --resume 11111111-aaaa --model sonnet --effort max", self.calls[0])
        self.assertEqual(state.run("claude-1")["model"], "sonnet")
        # The transcript still says Opus, until the next reply: show what was asked for.
        asked = dict(model="sonnet", effort="max", instead_of=sessions._switched["claude-1"])
        look = conversation.glance(dict(row, asked=asked))
        self.assertEqual((look["model_name"], look["effort"], look["context"]["percent"]), ("Sonnet", "max", 10))
        with open(self.home / ".claude/projects/-x/11111111-aaaa.jsonl", "a") as f:
            f.write(json.dumps(dict(type="assistant", effort="low", message=dict(role="assistant", model="claude-haiku-5-5", content=[], usage=dict(input_tokens=5, output_tokens=5)))) + "\n")
        self.assertEqual(conversation.glance(dict(row, asked=asked))["model_name"], "Haiku 5.5")

    def test_switch_refuses_what_would_lose_something(self):
        self.claude()
        row = self.running(status="busy")
        self.rows = [row]
        self.refused(409, sessions.restart, row, "sonnet", "")                          # it is working
        self.refused(409, sessions.restart, dict(row, managed=False), "sonnet", "")     # not ours
        sessions.restart(row, "sonnet", "", force=True)
        self.rows = [row, dict(row, pid=43, tmux="claude-2")]
        with patch.object(Claude, "locate", return_value=agents.base.Ref("claude", "11111111-aaaa", Path("x"))):
            self.refused(409, sessions.restart, row, "sonnet", "", True)                # two that look the same
        with patch.object(Claude, "locate", return_value=agents.base.Ref("claude")):
            self.refused(409, sessions.restart, dict(row, first="Fix it"), "sonnet", "", True)   # which conversation?

    def test_opencode_is_switched_by_typing(self):
        OpenCode().remember([])
        agents.get("opencode").remember([dict(id="x/big", name="Big One", window=1)])
        row = dict(pid=9, provider="opencode", cwd=self.cwd, age=60, tmux="opencode-1", managed=True)
        self.screens = ["  Select model\n", "chat\n Build · Big One OpenCode\n  /a/folder"]
        with patch.object(sessions, "type_text") as typed:
            sessions.restart(row, "x/big", "")
        self.assertEqual([c.args[1] for c in typed.call_args_list], ["/models", "Big One"])
        self.screens = ["  Select model\n", "chat\n Build · Other OpenCode\n"]
        with patch.object(sessions, "type_text"):
            self.assertIn("didn't take Big One", self.refused(409, sessions.restart, row, "x/big", ""))
        self.assertEqual(self.calls[-1][-1], "Escape")

    def test_long_first_prompts_are_typed(self):
        with patch.object(sessions.threading, "Thread") as thread:
            sessions.start(launch.fresh(dict(provider="claude", cwd=self.cwd, prompt="x" * 7000)))
        self.assertEqual(thread.call_args.kwargs["args"][3], "x" * 7000)
        self.assertNotIn("xxx", " ".join(self.calls[0]))

    def test_compact_in_place(self):
        self.claude()
        row = self.running()
        with patch.object(sessions, "type_text") as typed:
            sessions.compact_here(row, "keep the\nnames")
        typed.assert_called_once_with("claude-1", "/compact keep the names")
        self.refused(409, sessions.compact_here, dict(row, tmux=""))
        self.refused(409, sessions.compact_here, self.running(status="busy"))
        with patch.object(sessions, "type_text") as typed:   # Codex takes no note
            sessions.compact_here(dict(row, provider="codex"), "keep it")
        typed.assert_called_once_with("claude-1", "/compact")


class CompactTest(Base):
    def setUp(self):
        super().setUp()
        self.claude()
        compact._jobs.clear()
        events.reset() if hasattr(events, "reset") else None

    def run_job(self, data, said="## Goal\n" + "Fix the login bug, keep the session cookie. " * 3, code=0, rows=(), start=lambda plan: "codex-9", stop=None):
        seen = {}

        def fake(argv, **kwargs):
            seen.update(argv=argv, stdin=kwargs.get("input"), cwd=kwargs.get("cwd"))
            (transcript,) = Path(self.cwd, ".idlebeat").glob("transcript-*.md")
            seen["transcript"] = transcript.read_text()
            return subprocess.CompletedProcess(argv, code, said, "usage limit reached" if code else "")
        with patch.object(compact.subprocess, "run", side_effect=fake), patch.object(compact.threading, "Thread") as thread:
            job = compact.begin(data, list(rows), start, stop)
            thread.call_args.kwargs["target"](*thread.call_args.kwargs["args"])
        return job, seen, compact.jobs()[0]

    def test_one_agent_writes_another_carries_on(self):
        plans = []
        job, seen, done = self.run_job(dict(key=KEY, provider="claude", model="haiku", note="the cookie", into=dict(provider="codex", model="gpt-6-luna", effort="low")),
                                       start=lambda p: plans.append(p) or "codex-9")
        self.assertEqual((job["status"], job["stage"], job["before"]), ("running", "Reading the conversation", 100000))
        self.assertEqual((done["status"], done["name"], done["writer"], done["into"]), ("done", "codex-9", "claude", "codex"))
        self.assertIn("haiku", seen["argv"])
        self.assertIn("the cookie", " ".join(seen["argv"]) + (seen["stdin"] or ""))
        self.assertIn("Fix the login bug", seen["transcript"])
        (plan,) = plans
        self.assertEqual((plan.agent.id, plan.model, plan.effort, str(plan.folder)), ("codex", "gpt-6-luna", "low", self.cwd))
        self.assertIn("keep the session cookie", Path(plan.file).read_text())
        self.assertIn(Path(plan.file).name, plan.prompt)
        self.assertEqual([f.name[:6] for f in Path(self.cwd, ".idlebeat").glob("*.md")], ["brief-"])   # nothing else is left behind

    def test_the_old_session_is_stopped_only_once_the_new_one_runs(self):
        row = self.running()
        stopped = []
        self.run_job(dict(pid=42, provider="claude", stop=True), rows=[row], stop=stopped.append)
        self.assertEqual(stopped, ["claude-1"])

        def broken(plan):
            raise Refused(409, "Codex couldn't start")
        job, _, done = self.run_job(dict(pid=42, provider="claude", stop=True), rows=[row], stop=stopped.append, start=broken)
        self.assertEqual((done["status"], done["error"], len(stopped)), ("failed", "Codex couldn't start", 1))

    def test_a_failure_says_why(self):
        _, _, done = self.run_job(dict(key=KEY, provider="codex"), code=1, said="")
        self.assertEqual(done["status"], "failed")
        self.assertIn("usage limit reached", done["error"])
        _, _, done = self.run_job(dict(key=KEY, provider="codex"), said="Hm.")
        self.assertEqual(done["status"], "failed")

    def test_checks_before_it_starts(self):
        agents.save(dict(name="Parrot", command="parrot"))
        self.refused(400, compact.begin, dict(key=KEY, provider="parrot"), [], None)
        self.refused(400, compact.begin, dict(key=KEY, provider="nobody"), [], None)
        self.refused(404, compact.begin, dict(key="claude:gone-gone", provider="claude"), [], None)
        with patch.object(compact.threading, "Thread"):
            compact.begin(dict(key=KEY, provider="claude"), [], None)
            self.refused(409, compact.begin, dict(key=KEY, provider="claude"), [], None)   # one at a time
            self.assertEqual(compact.writing(), {("claude", self.cwd)})

    def test_long_conversations_keep_their_start_and_end(self):
        text = compact.cut("A" * 50000 + "B" * 400000 + "C" * 50000)
        self.assertLess(len(text), compact.HEAD + compact.TAIL + 200)
        self.assertTrue(text.startswith("AAA") and text.endswith("CCC") and "left out" in text)

    def test_its_own_runs_stay_out_of_the_history(self):
        jsonl = test_agents.jsonl
        jsonl(self.home / ".codex/sessions/2026/12/09/rollout-x-01a2cccc-0000.jsonl", [
            dict(type="session_meta", payload=dict(id="01a2cccc-0000", cwd=self.cwd)),
            dict(type="response_item", payload=dict(type="message", role="user", content=[dict(type="input_text", text=compact.TASK)]))])
        self.assertEqual([i["key"] for i in history.search(one_shot=True)["items"]], [KEY])


class ApiTest(Base, test_manager.ServerTest):
    def setUp(self):
        Base.setUp(self)
        test_manager.ServerTest.setUp(self)
        p = patch.object(sessions, "rows", side_effect=lambda: self.rows)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(agents, "_ask", return_value=[])   # no CLI to ask for its models
        p.start()
        self.addCleanup(p.stop)
        self.rows = []
        self.claude()

    def get(self, path, key="operator"):
        code, body = self.request(path, key)
        return code, json.loads(body)

    def post(self, path, payload, key="operator"):
        code, body = self.request(path, key, payload)
        return code, json.loads(body)

    def test_viewers_see_no_words(self):
        for path in ("/api/agents", "/api/history", "/api/conversation?key=" + KEY, "/api/jobs", "/api/export?key=" + KEY, "/api/inbox", "/api/screen?pid=1"):
            self.assertEqual(self.get(path, "viewer")[0], 403, path)
        for path in api.POST:
            self.assertEqual(self.post(path, {}, "viewer")[0], 403, path)
        self.rows = [self.running()]
        (row,) = self.get("/api/sessions", "viewer")[1]["sessions"]
        self.assertEqual((row["title"], row["prompt"], row["key"], row["model_name"], row["context"]["percent"]), ("", "", "", "Opus 5.5", 10))
        self.assertFalse({"asked", "first", "resumed"} & set(row))
        self.rows = [self.running()]
        (row,) = self.get("/api/sessions")[1]["sessions"]
        self.assertEqual((row["title"], row["key"], row["can_switch"], row["can_compact"]), ("Login fix", KEY, True, True))

    def test_history_and_conversations(self):
        code, out = self.get("/api/history?q=login&limit=5")
        self.assertEqual((code, out["total"], out["items"][0]["key"]), (200, 1, KEY))
        code, out = self.get("/api/conversation?key=" + KEY)
        self.assertEqual((code, out["cwd"], out["pid"], [m["text"] for m in out["messages"]]), (200, self.cwd, 0, ["Fix the login bug", "Done."]))
        self.assertEqual(self.get("/api/conversation?key=claude:not-a-session")[0], 404)
        self.assertEqual(self.get("/api/agents")[1]["folders"], [self.cwd])
        self.assertEqual(self.get("/api/conversation?key=%s&subagent=nope" % KEY)[0], 404)

    def test_export_of_an_older_session(self):
        code, out = self.get("/api/export?key=" + KEY)
        self.assertEqual(code, 200)
        code, body = self.request(out["url"])
        self.assertEqual(code, 200)
        self.assertIn(b"Fix the login bug", body)
        parts = out["url"].split("/")
        parts[3] = "claude:22222222-bbbb"
        self.assertEqual(self.request("/".join(parts))[0], 403)   # the signature is for one session only

    def test_agents_can_be_added_only_where_that_is_safe(self):
        spec = dict(agent=dict(name="Parrot", command="parrot"))
        self.assertEqual(self.post("/api/agents/save", spec)[0], 403)
        self.assertFalse(self.get("/api/agents")[1]["can_add"])
        state.setting("custom_agents", "on")
        self.assertEqual(self.post("/api/agents/save", spec)[1]["agent"]["id"], "parrot")
        self.assertEqual(self.post("/api/agents/save", dict(agent=dict(name="Parrot", command=""), editing="parrot"))[0], 400)
        self.assertIn("parrot", [a["id"] for a in self.get("/api/agents")[1]["agents"]])
        self.assertNotIn("spec", self.get("/api/sessions")[1]["agents"][-1])
        self.rows = [dict(self.running(), provider="parrot")]
        self.assertEqual(self.post("/api/agents/delete", dict(id="parrot"))[0], 409)   # or its session would be out of sight
        self.rows = []
        self.assertEqual(self.post("/api/agents/delete", dict(id="parrot"))[0], 200)
        self.assertEqual(self.post("/api/agents/delete", dict(id="claude"))[0], 404)

    def test_continue_switch_and_compact(self):
        with patch.object(sessions, "start", return_value="claude-9") as start:
            code, out = self.post("/api/handoff", dict(key=KEY, provider="claude", mode="resume", model="opus"))
            self.assertEqual((code, out["name"], start.call_args.args[0].resume), (200, "claude-9", "11111111-aaaa"))
        self.assertEqual(self.post("/api/switch", dict(pid=1, model="opus")), (404, "That session has ended"))
        self.assertEqual(self.post("/api/switch", dict(pid=1, model="no good"))[0], 400)
        self.assertEqual(self.post("/api/compact", dict(pid=1, here=True))[0], 404)
        with patch.object(compact, "begin", return_value=dict(id="j")) as begin:
            self.assertEqual(self.post("/api/compact", dict(key=KEY, provider="codex")), (200, dict(ok=True, job=dict(id="j"))))
            self.assertEqual(begin.call_args.args[0]["key"], KEY)
        for path in ("/api/handoff", "/api/start", "/api/compact", "/api/switch", "/api/keys", "/api/send", "/api/stop"):
            self.assertIn(self.post(path, dict(pid=[1], key=7, name={}, provider=3, model=4))[0], (400, 404), path)

    def test_switching_keeps_what_is_not_mentioned(self):
        row = dict(pid=5, provider="claude", tmux="claude-1", managed=True, cwd="/x")
        now = dict(model="claude-opus-5-5", effort="high", model_name="Opus 5.5", context={})
        with patch.object(api.sessions, "find", return_value=row), patch.object(api.conversation, "ref_of", return_value=None), \
                patch.object(api.conversation, "context", return_value=now), patch.object(api.sessions, "restart", return_value="claude-1") as restart:
            for asked, want in (({"effort": "low"}, ("claude-opus-5-5", "low")), ({"model": "sonnet"}, ("sonnet", "high")),
                                ({"model": "", "effort": ""}, ("", ""))):
                self.assertEqual(self.post("/api/switch", dict(asked, pid=5))[0], 200)
                restart.assert_called_with(row, *want, False)


# The base classes' own tests run in their own files.
for name in [n for n in dir(test_manager.ServerTest) if n.startswith("test_")]:
    setattr(ApiTest, name, None)

if __name__ == "__main__":
    unittest.main()
