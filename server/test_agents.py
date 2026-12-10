"""The adapters in agents/: models, context, older sessions; and the agents added in the app."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import agents
import conversation
import history
import launch
import places
import state
from agents import custom
from agents.agy import Agy, fields
from agents.claude import Claude
from agents.codex import Codex
from agents.gemini import Gemini
from agents.opencode import OpenCode
from test_features import FakeHome, jsonl


def varint(n):
    out = b""
    while True:
        n, low = n >> 7, n & 127
        out += bytes([low | (128 if n else 0)])
        if not n:
            return out


def proto(*pairs):
    """A protobuf message from (number, value) pairs: ints, str, bytes or nested tuples of pairs."""
    out = b""
    for number, value in pairs:
        if isinstance(value, int):
            out += varint(number << 3) + varint(value)
        else:
            value = value.encode() if isinstance(value, str) else proto(*value) if isinstance(value, tuple) else value
            out += varint(number << 3 | 2) + varint(len(value)) + value
    return out


class Base(FakeHome):
    """A made-up home folder, a made-up state folder, and every CLI "installed"."""

    def setUp(self):
        super().setUp()
        self.home = self.home.resolve()
        (self.home / "Desktop/app").mkdir(parents=True)
        self.cwd = str(self.home / "Desktop/app")
        for target in (patch.object(places, "home", return_value=self.home), patch.object(transcript_home(), "home", return_value=self.home),
                       patch.object(state, "STATE", self.home / "state"), patch.object(agents.base.shutil, "which", side_effect=lambda c: "/usr/bin/" + c)):
            target.start()
            self.addCleanup(target.stop)
        agents.reload()
        history.forget()
        self.addCleanup(agents.reload)
        self.addCleanup(history.forget)

    def claude(self, ident="11111111-aaaa", **extra):
        path = self.home / ".claude/projects/-x" / (ident + ".jsonl")
        jsonl(path, [
            dict(type="user", cwd=self.cwd, entrypoint=extra.get("entry", "cli"), timestamp="2026-12-09T10:00:00Z", message=dict(role="user", content="Fix the login bug")),
            dict(type="assistant", timestamp="2026-12-09T10:01:00Z", effort="high", message=dict(
                role="assistant", model="claude-opus-5-5", content=[dict(type="text", text="Done.")],
                usage=dict(input_tokens=10, cache_read_input_tokens=90000, cache_creation_input_tokens=9000, output_tokens=990))),
            dict(type="ai-title", aiTitle="Login fix"), dict(type="last-prompt", lastPrompt="Fix the login bug")])
        return path

    def codex(self, ident="01a2aaaa-bbbb-7000-8000-000000000001", source="cli"):
        path = self.home / ".codex/sessions/2026/12/09" / ("rollout-2026-12-09T10-00-00-" + ident + ".jsonl")
        jsonl(path, [
            dict(timestamp="2026-12-09T11:00:00Z", type="session_meta", payload=dict(id=ident, cwd=self.cwd, timestamp="2026-12-09T11:00:00Z", source=source)),
            dict(type="turn_context", payload=dict(model="gpt-6-luna", effort="medium")),
            dict(type="response_item", payload=dict(type="message", role="user", content=[dict(type="input_text", text="Write the tests")])),
            dict(type="response_item", payload=dict(type="message", role="assistant", content=[dict(type="output_text", text="Written.")])),
            dict(type="event_msg", payload=dict(type="token_count", info=dict(last_token_usage=dict(total_tokens=50000), model_context_window=200000)))])
        return path

    def opencode(self):
        folder = self.home / ".local/share/opencode"
        folder.mkdir(parents=True)
        db = sqlite3.connect(folder / "opencode.db")
        db.execute("CREATE TABLE session (id TEXT, directory TEXT, title TEXT, parent_id TEXT, time_created INT, time_updated INT, time_archived INT)")
        db.execute("CREATE TABLE message (id TEXT, session_id TEXT, time_created INT, data TEXT)")
        db.execute("CREATE TABLE part (id TEXT, message_id TEXT, time_created INT, data TEXT)")
        now = int(time.time() * 1000)
        for s, title, prompt in (("ses_one111", "Tidy the menu", "Tidy the menu"), ("ses_two222", "New session - 2026-12-10T00:00:00Z", "Add dark mode")):
            db.execute("INSERT INTO session VALUES (?,?,?,NULL,?,?,NULL)", (s, self.cwd, title, now - 5000, now - (0 if "one" in s else 1000)))
            db.execute("INSERT INTO message VALUES (?,?,?,?)", (s + "m1", s, now - 4000, json.dumps(dict(role="user"))))
            db.execute("INSERT INTO part VALUES (?,?,?,?)", (s + "p1", s + "m1", now - 4000, json.dumps(dict(type="text", text=prompt))))
            db.execute("INSERT INTO message VALUES (?,?,?,?)", (s + "m2", s, now - 3000, json.dumps(dict(
                role="assistant", modelID="big-pickle", providerID="opencode", variant="high", time=dict(completed=1) if "one" in s else {},
                tokens=dict(input=100, output=20, reasoning=0, cache=dict(read=880, write=0))))))
            db.execute("INSERT INTO part VALUES (?,?,?,?)", (s + "p2", s + "m2", now - 3000, json.dumps(dict(type="text", text="Tidied."))))
        db.commit()
        db.close()

    def agy(self, ident="0a0a0a0a-1111-2222-3333-444444444444"):
        folder = self.home / ".gemini/antigravity-cli"
        (folder / "conversations").mkdir(parents=True)
        db = sqlite3.connect(folder / "conversation_summaries.db")
        db.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT, workspace_uris TEXT, last_modified_time TEXT, nesting_depth INT, status TEXT)")
        db.execute("INSERT INTO conversation_summaries VALUES (?,?,?,?,?,0,?)", (ident, "Plan the trip", "", json.dumps(["file://" + self.cwd]), "2026-12-09T12:00:00Z", "CASCADE_RUN_STATUS_RUNNING"))
        db.commit()
        db.close()
        db = sqlite3.connect(folder / "conversations" / (ident + ".db"))
        db.execute("CREATE TABLE steps (idx INT, step_type INT, step_payload BLOB, metadata BLOB, error_details BLOB)")
        db.execute("CREATE TABLE gen_metadata (idx INT, data BLOB)")
        when = proto((1, ((1, 1796900000),)))
        db.execute("INSERT INTO steps VALUES (0,14,?,?,NULL)", (proto((19, ((2, "Plan the trip"),))), when))
        db.execute("INSERT INTO steps VALUES (1,15,?,?,NULL)", (proto((20, ((1, "Here is the plan."), (7, ((2, "run_command"), (3, '{"CommandLine": "ls"}')))))),
                                                                proto((1, ((1, 1796900060),)), (9, ((2, 1000), (3, 50), (5, 8950))))))
        db.execute("INSERT INTO gen_metadata VALUES (0,?)", (proto((3, ((6, 20000), (28, "gemini-4-neon-high")))),))
        db.commit()
        db.close()
        return ident


def transcript_home():
    import transcript
    return transcript


class ContextTest(Base):
    def test_claude(self):
        self.claude()
        out = conversation.read(history.find("claude:11111111-aaaa"))
        self.assertEqual((out["model_name"], out["context"]["window"], out["cwd"]), ("Opus 5.5", 1000000, self.cwd))
        self.assertEqual(out["context"]["used"], 100000)
        self.assertEqual(out["context"]["percent"], 10)
        self.assertTrue(out["can_fork"])

    def test_claude_windows(self):
        c = Claude()
        self.assertEqual([c.window(m) for m in ("claude-sonnet-4-5", "claude-sonnet-4-5[1m]", "claude-haiku-5-5")], [200000, 1000000, 1000000])
        self.assertEqual(c.window("claude-sonnet-4-5", 300000), 1000000)

    def test_codex(self):
        path = self.codex()
        out = conversation.read(history.find("codex:01a2aaaa-bbbb-7000-8000-000000000001"))
        self.assertEqual((out["model"], out["effort"], out["context"]), ("gpt-6-luna", "medium", dict(used=50000, window=200000, percent=25)))
        self.assertEqual([m["text"] for m in out["messages"]], ["Write the tests", "Written."])
        with open(path, "a") as f:   # compacting empties it
            f.write(json.dumps(dict(type="compacted", payload=dict(message="So far: tests."))) + "\n")
        out = conversation.read(history.find("codex:01a2aaaa-bbbb-7000-8000-000000000001"))
        self.assertEqual(out["messages"][-1]["kind"], "compact")

    def test_opencode(self):
        self.opencode()
        o = OpenCode()
        ref = o.find("ses_one111")
        self.assertEqual(o.usage(ref), dict(used=1000, window=0, model="opencode/big-pickle", effort="high"))
        self.assertEqual([(m["role"], m["text"]) for m in o.log(ref)[0].items], [("user", "Tidy the menu"), ("agent", "Tidied.")])
        row = dict(pid=1, cwd=self.cwd, age=60)
        self.assertEqual(o.locate(row).session, "ses_one111")                                   # the newest of the folder
        self.assertEqual(o.locate(dict(row, first="Add dark mode")).session, "ses_two222")      # unless we know what it was asked
        self.assertEqual(o.locate(dict(row, resumed="ses_two222")).session, "ses_two222")
        self.assertEqual(o.status(row), "idle")
        self.assertEqual(o.status(dict(row, resumed="ses_two222")), "busy")
        self.assertIsNone(o.find("nope"))
        self.assertEqual(sorted(e.title for e in o.past()), ["Add dark mode", "Tidy the menu"])

    def test_agy(self):
        ident = self.agy()
        a = Agy()
        ref = a.find(ident)
        self.assertEqual((ref.cwd, ref.title), (self.cwd, "Plan the trip"))
        self.assertEqual(a.usage(ref), dict(used=10000, window=20000, model="gemini-4-neon", effort="high"))
        self.assertEqual([(m["role"], m["text"]) for m in a.log(ref)[0].items],
                         [("user", "Plan the trip"), ("agent", "Here is the plan."), ("tool", "run_command: ls")])
        lock = str(self.home / ".gemini/antigravity-cli/presence" / (ident + ".lock"))
        row = dict(pid=1, cwd=self.cwd, age=60)
        with patch.object(transcript_home(), "open_files", return_value=[lock]):
            self.assertEqual(a.locate(row).session, ident)
            self.assertEqual(a.status(row), "busy")
        self.assertEqual(fields(b"\xff\xff\xff"), {})   # rubbish is not an error

    def test_slash_commands_are_not_prompts(self):
        self.assertEqual(transcript_home().clean_prompt("/compact keep the codeword"), "")
        self.assertEqual(transcript_home().clean_prompt("<command-name>/compact</command-name><command-args>x</command-args>"), "")
        self.assertEqual(transcript_home().clean_prompt("/review the diff"), "/review the diff")


class CommandTest(Base):
    def program(self, agent, **options):
        with patch.object(type(agent), "program", return_value=[agent.id]):
            return agent.argv(**options)

    def test_every_cli_gets_its_own_options(self):
        self.assertEqual(self.program(Claude(), prompt="hi", model="opus", effort="max"), ["claude", "--model", "opus", "--effort", "max", "hi"])
        self.assertEqual(self.program(Claude(), resume="abc", fork=True), ["claude", "--resume", "abc", "--fork-session"])
        self.assertEqual(self.program(Claude(), prompt="--help me"), ["claude", "--", "--help me"])
        codex = self.program(Codex(), resume="abc", model="gpt-6-luna", effort="low", prompt="go")
        self.assertEqual(codex, ["codex", "-c", "check_for_update_on_startup=false", "resume", "abc", "-m", "gpt-6-luna", "-c", 'model_reasoning_effort="low"', "go"])
        agy = Agy()
        agy.remember([dict(id="gemini-4-neon", name="Gemini 4 Neon", efforts=["low", "high"], default_effort="high")])
        self.assertEqual(self.program(agy, model="gemini-4-neon", effort="low", prompt="go"), ["agy", "--model", "gemini-4-neon-low", "-i", "go"])
        self.assertEqual(self.program(agy, model="gemini-4-neon"), ["agy", "--model", "gemini-4-neon-high"])
        self.assertEqual(self.program(OpenCode(), model="openai/gpt-6", prompt="go"), ["opencode", "--model", "openai/gpt-6", "--prompt", "go"])

    def test_opencode_is_retuned_in_its_own_pickers(self):
        o = OpenCode()
        o.remember([dict(id="openai/gpt-6", name="GPT-6", window=1)])
        self.assertEqual(o.retune("openai/gpt-6", "high"), [("/models", "Select model"), ("GPT-6", "· GPT-6"), ("/variants", "Select variant"), ("high", "· high")])
        self.assertEqual(o.at_start("", "openai/gpt-6", ""), [])
        self.assertEqual(Claude().retune("opus", "low"), [])

    def test_agents_run_inside_the_jail(self):
        jail = self.home / ".local/share/agent-jail"
        (jail / "bin").mkdir(parents=True)
        (jail / "agent-jail").write_text("#!/bin/sh\n")
        (jail / "agent-jail").chmod(0o755)
        self.assertEqual(Claude().program(), [str(jail / "agent-jail"), "/usr/bin/claude"])
        with patch.object(agents.base.shutil, "which", return_value=str(jail / "bin/claude")):
            self.assertEqual(Claude().program(), [str(jail / "bin/claude")])   # the shim goes through it by itself
        # ... which only shows them ~/Desktop and what was granted
        (self.home / "Documents").mkdir()
        (self.home / "granted").mkdir()
        allow = self.home / ".config/agent-jail/allow"
        allow.parent.mkdir(parents=True)
        allow.write_text("# folders\nro %s\n" % (self.home / "granted"))
        self.assertEqual(places.usable(str(self.home / "granted"))[1], "")
        self.assertIn("sandboxed", places.usable(str(self.home / "Documents"))[1])
        self.assertEqual(places.usable("")[0], self.home / "Desktop")


class CustomTest(Base):
    GOOD = dict(name="Parrot", command="parrot --loud", model_args="--model {model}", models="tiny, huge", compact="/squash")

    def test_add_change_remove(self):
        agent = agents.save(self.GOOD)
        self.assertEqual((agent.id, agent.which()), ("parrot", "/usr/bin/parrot"))
        self.assertEqual(agent.argv(prompt="hi", model="huge"), ["/usr/bin/parrot", "--loud", "--model", "huge"])   # the prompt is typed
        self.assertTrue(agent.types_prompt())
        agents.reload()
        self.assertEqual([m["id"] for m in agents.get("parrot").models()], ["tiny", "huge"])
        agents.save(dict(self.GOOD, name="Macaw", prompt_args="-i {prompt}"), "parrot")
        self.assertEqual((agents.get("parrot").name, agents.get("parrot").argv(prompt="a b")), ("Macaw", ["/usr/bin/parrot", "--loud", "-i", "a b"]))
        self.assertEqual(os.stat(state.STATE / "agents.json").st_mode & 0o777, 0o600)
        self.assertTrue(agents.remove("parrot"))
        self.assertFalse(agents.remove("claude"))
        self.assertIsNone(agents.get("parrot"))

    def test_says_what_is_wrong(self):
        for spec in (dict(self.GOOD, name=""), dict(self.GOOD, command=""), dict(self.GOOD, command="a 'b"), dict(self.GOOD, name="Codex"), dict(self.GOOD, name="!!"),
                     dict(self.GOOD, model_args="--model"), dict(self.GOOD, command="bash -c 'x'"), dict(self.GOOD, command="python3"),
                     dict(self.GOOD, name="a\nb"), dict(self.GOOD, models=[1]), "parrot"):
            with self.assertRaises(ValueError):
                agents.save(spec)
        self.assertEqual(len(agents.everyone()), len(agents.BUILTIN))

    def test_only_its_own_processes(self):
        parrot = custom.Custom(custom.clean(dict(name="Parrot", command="python3 /opt/parrot.py")))
        self.assertTrue(parrot.owns("/usr/bin/python3.14", ["python3", "/opt/parrot.py", "-v"]))
        self.assertFalse(parrot.owns("/usr/bin/python3.14", ["python3", "/opt/other.py"]))
        qwen = custom.Custom(custom.clean(dict(name="Qwen", command="qwen")))
        self.assertTrue(qwen.owns("/usr/bin/node", ["node", "/usr/local/bin/qwen"]))
        self.assertTrue(qwen.owns("/opt/qwen", ["qwen"]))
        self.assertFalse(qwen.owns("/usr/bin/vim", ["vim", "qwen"]))

    def test_its_terminal_is_its_conversation(self):
        agents.save(self.GOOD)
        with state.database() as db:
            state.note_run(db, "parrot-1", "parrot", self.cwd, model="tiny", title="Say hello")
        file = state.screen_file("parrot-1")
        file.parent.mkdir()
        file.write_text("> Say hello\nHELLO\n")
        (entry,) = history.search(provider="parrot")["items"]
        self.assertEqual((entry["key"], entry["title"], entry["resume"], entry["model"]), ("parrot:parrot-1", "Say hello", False, "tiny"))
        out = conversation.read(history.find("parrot:parrot-1"))
        self.assertEqual([m["role"] for m in out["messages"]], ["user", "screen"])
        self.assertIn("what its terminal showed", conversation.markdown(out))
        plan = launch.onward(dict(key="parrot:parrot-1", provider="codex"), [])
        self.assertIn("HELLO", Path(plan.file).read_text())

    def test_screen_files_stay_in_their_folder(self):
        self.assertEqual(state.screen_file("a-1").parent, state.STATE / "screens")
        for name in ("../x", "a/b", "", ".hidden", "a" * 99):
            self.assertEqual(str(state.screen_file(name)), os.devnull)


class HistoryTest(Base):
    def test_lists_searches_and_pages(self):
        self.claude()
        self.claude("22222222-bbbb", entry="sdk-cli")
        self.codex()
        out = history.search()
        self.assertEqual([i["key"] for i in out["items"]][-1:] and out["counts"], dict(claude=1, codex=1))
        self.assertEqual((out["total"], out["hidden"], out["more"]), (2, 1, False))
        self.assertEqual(history.search(one_shot=True)["total"], 3)
        self.assertEqual([i["title"] for i in history.search(query="LOGIN")["items"]], ["Login fix"])
        self.assertEqual(history.search(query="app gpt-6")["items"][0]["provider"], "codex")
        self.assertEqual(history.search(query="nothing like it")["total"], 0)
        page = history.search(one_shot=True, offset=1, limit=1)
        self.assertEqual((len(page["items"]), page["more"]), (1, True))
        live = history.search(provider="claude", live={"claude:11111111-aaaa": 99})["items"][0]
        self.assertEqual((live["pid"], live["resume"], live["context"]["percent"]), (99, True, 10))

    def test_an_unusable_folder_is_explained(self):
        self.claude()
        os.rmdir(self.cwd)
        (entry,) = history.search()["items"]
        self.assertFalse(entry["resume"])
        self.assertIn("folder", entry["why"])

    def test_a_broken_cli_hides_nothing_else(self):
        self.codex()
        with patch.object(Claude, "past", side_effect=RuntimeError("odd file")), patch("sys.stderr"):
            self.assertEqual(history.search()["total"], 1)

    def test_keys(self):
        self.claude()
        for key in ("", None, "claude", "claude:", "claude:../../etc/passwd", "who:11111111-aaaa", 5, ["x"]):
            self.assertIsNone(history.find(key))


class CatalogTest(Base):
    def test_slow_clis_answer_from_last_time(self):
        calls = []

        def ask(self):
            calls.append(1)
            return [agents.base.model("opencode/big-pickle", "Big Pickle", window=5)]
        with patch.object(OpenCode, "models", ask), patch.object(Agy, "models", lambda self: []), patch.object(Gemini, "models", lambda self: []):
            found = {a["id"]: a for a in agents.catalog(wait=True)["agents"]}
            self.assertEqual([m["name"] for m in found["opencode"]["models"]], ["Big Pickle"])
            agents.reload()   # as after a restart
            self.assertEqual([m["id"] for m in agents.models(agents.get("opencode"))], ["opencode/big-pickle"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(agents.get("opencode").model_name("opencode/big-pickle"), "Big Pickle")

    def test_a_cli_that_fails_is_only_empty(self):
        with patch.object(OpenCode, "models", side_effect=OSError("broken")), patch("builtins.print"):
            self.assertEqual(agents.models(agents.get("opencode"), wait=True), [])


if __name__ == "__main__":
    unittest.main()
