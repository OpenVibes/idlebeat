"""The hierarchy: who started whom, what became of them, and whose limit they use."""
import io
import json
import time
import unittest
import urllib.error
from unittest.mock import patch

import agents
import crew
import discovery
import events
import limits
import sessions
import state
import test_manager
import transcript
from launch import Refused
from test_features import FakeHome


def node(ident, state_="idle", boss="", **more):
    return dict(dict(id=ident, aliases=[ident], boss=boss, kind="session", agent="codex", name=ident, role="", task="", note="", model="", effort="", state=state_,
                     context=0, cwd="/x", where="tmux", tmux="", pid=1, mode="interactive", sandboxed=False, started=1000, ended=0, account={}), **more)


class CrewCase(test_manager.ServerTest):
    def setUp(self):
        super().setUp()
        for m in (crew, limits, events):
            m.reset()
            self.addCleanup(m.reset)
        p = patch.object(limits, "_read_files", return_value=dict(glasses=[], accounts={}))
        p.start()
        self.addCleanup(p.stop)

    def live(self, *nodes, at=None):
        crew._local = list(nodes)
        crew.follow(time.time() if at is None else at)

    def shown(self):
        return {n["name"]: n for n in crew.tree()["nodes"]}


class TreeTest(CrewCase):
    def test_a_job_from_start_to_done(self):
        crew.add("tmux:job-1", "claude:boss-session", "Build the page", "Builder", "A landing page", job=True)
        self.assertEqual(self.shown()["Build the page"]["state"], "starting")
        self.live(node("claude:boss-session"), node("codex:abcdef1", "working", aliases=["codex:abcdef1", "tmux:job-1@" + crew.here()]))
        found = self.shown()["Build the page"]
        self.assertEqual((found["state"], found["role"], found["task"]), ("working", "Builder", "A landing page"))
        self.assertEqual(found["boss"], self.shown()["claude:boss-session"]["id"])
        crew.done("tmux:job-1")
        self.live(node("claude:boss-session"))
        self.assertEqual(self.shown()["Build the page"]["state"], "done")
        self.assertEqual(events.since(0, events.BOOT)["events"], [])

    def test_two_agents_on_one_conversation_stay_two(self):
        rows = [dict(pid=p, provider="claude", cwd="/x", age=5, tmux="", pane=pane, managed=False, terminal="", active=False, mode="headless", sandboxed=True, where="tmux")
                for p, pane in ((5, "one"), (6, "two"))]
        crew.add("tmux:two", "claude:boss-session", "Second", job=True)
        with patch.object(crew.conversation, "glance", return_value=dict(key="claude:same-id", title="T", prompt="", model="", model_name="", effort="", context=dict(percent=0))), \
                patch.object(crew.conversation, "ref_of", return_value=None):
            nodes = crew.scan(rows, lambda row: None)
        self.assertEqual([n["id"] for n in nodes], ["claude:same-id", "tmux:two@" + crew.here()])
        self.assertEqual(self.shown()["Second"]["state"], "working")

    def test_other_computers_are_known_after_a_restart(self):
        crew.received(dict(device=dict(id="0123abcd", name="Laptop", os="mac"), nodes=[node("claude:far-away", "working")]))
        crew._remote.clear()
        crew._recalled = False
        self.assertEqual(self.shown()["claude:far-away"]["state"], "working")

    def test_a_job_that_vanishes_went_down(self):
        crew.add("tmux:job-1", "claude:boss-session", "Tests", job=True)
        now, job = time.time(), node("tmux:job-1@" + crew.here(), "working", mode="headless")
        self.live(node("claude:boss-session"), job, at=now)
        self.live(node("claude:boss-session"), at=now + 5)
        self.assertEqual(self.shown()["Tests"]["state"], "working")      # a moment to say it is done
        self.live(node("claude:boss-session"), at=now + 30)
        self.assertEqual(self.shown()["Tests"]["state"], "down")
        self.assertEqual([e["kind"] for e in events.since(0, events.BOOT)["events"]], ["down"])
        self.live(node("claude:boss-session"), at=now + 60)               # said once
        self.assertEqual(len(events.since(0, events.BOOT)["events"]), 1)
        self.live(node("claude:boss-session"), job, at=now + 70)          # and it can come back
        self.assertEqual(self.shown()["Tests"]["state"], "working")

    def test_a_job_that_never_started_and_one_that_failed(self):
        now = time.time()
        crew.add("tmux:a", "claude:boss-session", "Never", job=True)
        crew.add("tmux:b", "claude:boss-session", "Broke", job=True)
        crew.done("tmux:b", False, "out of memory")
        self.live(at=now + 100)
        self.assertEqual({k: v["state"] for k, v in self.shown().items()}, {"Never": "down", "Broke": "failed"})
        self.assertEqual(len(events.since(0, events.BOOT)["events"]), 2)

    def test_one_shot_children_found_by_themselves_just_end(self):
        now, boss = time.time(), node("claude:boss-session", "working")
        self.live(boss, node("codex:child-1", "working", boss="claude:boss-session", mode="headless"), at=now)
        self.live(boss, at=now + 40)
        found = self.shown()["codex:child-1"]
        self.assertEqual((found["state"], found["boss"]), ("ended", "claude:boss-session"))
        self.assertEqual(crew.forget(finished=True)["gone"], 1)
        self.assertNotIn("codex:child-1", self.shown())

    def test_sessions_that_work_alone_are_not_written_down(self):
        self.live(node("claude:alone-1", "working"))
        self.assertEqual(crew.records(), [])
        self.assertEqual(self.shown()["claude:alone-1"]["boss"], "")

    def test_nobody_ends_up_below_themselves(self):
        crew.add("tmux:a", "tmux:b", "A")
        with self.assertRaises(Refused):
            crew.add("tmux:b", "tmux:a", "B")
        with self.assertRaises(Refused):
            crew.move("tmux:a", "tmux:a")
        nodes = [dict(id="1", boss="2"), dict(id="2", boss="1"), dict(id="3", boss="1")]
        crew.untangle(nodes)
        self.assertEqual(sorted(n["boss"] for n in nodes), ["", "1", "1"])

    def test_the_users_choice_beats_what_was_found(self):
        self.live(node("claude:boss-one"), node("claude:boss-two"), node("codex:child-1", boss="claude:boss-one"))
        crew.move("codex:child-1", "claude:boss-two")
        self.live(node("claude:boss-one"), node("claude:boss-two"), node("codex:child-1", boss="claude:boss-one"))
        self.assertEqual(self.shown()["codex:child-1"]["boss"], "claude:boss-two")
        crew.move("codex:child-1", "")
        self.assertEqual(self.shown()["codex:child-1"]["boss"], "")

    def test_old_trees_are_forgotten_only_when_everyone_is_finished(self):
        now = time.time()
        self.live(node("claude:boss-session"), node("codex:child-1", boss="claude:boss-session"), at=now)
        self.live(node("claude:boss-session"), at=now + 30)
        self.live(node("claude:boss-session"), at=now + crew.KEEP + 60)
        self.assertEqual(len(crew.records()), 2)
        self.live(at=now + crew.KEEP + 100)
        self.live(at=now + 2 * crew.KEEP + 200)
        self.assertEqual(crew.records(), [])

    def test_bad_names(self):
        for bad in ("", "nothing", "tmux:$(x)", "a" * 300, 7):
            with self.assertRaises(Refused):
                crew.add(bad)


class OtherComputersTest(CrewCase):
    def report(self, *nodes, **more):
        return dict(dict(device=dict(id="0123abcd", name="Laptop", os="mac"), nodes=list(nodes), glasses=[], accounts={}), **more)

    def test_a_tree_over_two_computers(self):
        crew.received(self.report(node("claude:manager-1", "working", where="Claude")))
        crew.add("tmux:job-1", "claude:manager-1", "Server work", job=True)
        self.live(node("tmux:job-1@" + crew.here(), "working"))
        found = crew.tree()
        self.assertEqual([d["name"] for d in found["devices"]][1:], ["Laptop"])
        by = {n["name"]: n for n in found["nodes"]}
        self.assertEqual(by["Server work"]["boss"], by["claude:manager-1"]["id"])
        self.assertEqual((by["Server work"]["local"], by["claude:manager-1"]["local"]), (True, False))

    def test_a_silent_computer_is_offline_not_down(self):
        now = time.time()
        crew.add("tmux:job-1", "claude:manager-1", "Work")
        crew.received(self.report(node("claude:manager-1", "working")), now=now - crew.QUIET - 60)
        crew.follow(now)
        by = {n["name"]: n for n in crew.tree()["nodes"]}
        self.assertEqual(by["claude:manager-1"]["state"], "offline")
        self.assertEqual(events.since(0, events.BOOT)["events"], [])

    def test_reports_are_checked(self):
        for bad in ({}, dict(device=dict(id="x"), nodes=[]), self.report(), ):
            if bad.get("device", {}).get("id") == "0123abcd":
                bad["device"]["id"] = crew.here()
            with self.assertRaises(Refused):
                crew.received(bad)
        crew.received(self.report(node("claude:manager-1", name="x" * 5000, evil="<b>", pid="1; rm"), "junk", dict(id=5), glasses=["x", dict(agent="codex", windows=[
            dict(title="Week", left=900, resets_at="soon")])]))
        kept = crew._remote["0123abcd"]
        self.assertEqual((len(kept["nodes"]), len(kept["nodes"][0]["name"]), kept["nodes"][0]["pid"]), (1, 300, 0))
        self.assertNotIn("evil", kept["nodes"][0])
        self.assertEqual(kept["glasses"][0]["windows"][0], dict(title="Week", minutes=0, left=100, resets_at=0))

    def test_endpoints_need_an_operator(self):
        with patch.object(sessions, "rows", return_value=[]):
            self.assertEqual(self.request("/api/crew", "viewer")[0], 403)
            status, body = self.request("/api/crew", "operator")
            found = json.loads(body)
            self.assertEqual((status, found["nodes"], found["juice"]["connected"]), (200, [], False))
            self.assertEqual(self.request("/api/crew/report", "viewer", self.report())[0], 403)
            self.assertEqual(self.request("/api/crew/report", "operator", self.report())[0], 200)
            self.assertEqual(self.request("/api/crew/add", "operator", dict(ref="tmux:a", boss="tmux:a"))[0], 409)
            self.assertEqual(self.request("/api/crew/share", "operator", dict(servers=[]))[0], 400)

    def test_mcp_tools(self):
        with state.database() as db:
            db.execute("INSERT INTO accounts VALUES ('bots','agent',?)", (state.digest("bots"),))

        def tool(which, **args):
            result = json.loads(self.request("/mcp", "bots", dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=which, arguments=args)))[1])["result"]
            return result["content"][0]["text"], result.get("isError", False)
        self.live(node("claude:manager-1", "working"))
        self.assertFalse(tool("link_agent", agent="tmux:job-1", boss="claude:manager-1", name="Reviewer")[1])
        text, _ = tool("list_agents")
        self.assertRegex(text, r"(?s)^- claude:manager-1 \[working\].*\n  - Reviewer \[starting\]")
        self.assertFalse(tool("agent_done", agent="tmux:job-1")[1])
        text, wrong = tool("agent_done", agent="tmux:nobody")
        self.assertTrue(wrong and text.startswith("No agent tmux:nobody in the hierarchy"))


class ScanTest(CrewCase):
    def test_ancestors(self):
        procs = {10: (1,), 20: (10,), 21: (20,), 30: (21,)}
        self.assertEqual(discovery.ancestors(procs, 30, {10, 20}), [20, 10])
        self.assertEqual(discovery.ancestors(procs, 99, {10}), [])

    def test_children_by_process_and_states(self):
        rows = [discovery.process(10, 1, "codex", "/x", "", 60), discovery.process(30, 21, "gemini", "/x", "", 5, how="headless", above=[25, 10]),
                discovery.process(40, 1, "agy", "/x", "", 5, cpu=50)]
        with patch.object(crew.conversation, "ref_of", return_value=None):
            nodes = crew.scan(rows, lambda r: None, now=5000)
            by = {n["pid"]: n for n in nodes}
            self.assertEqual(by[30]["boss"], by[10]["id"])
            self.assertEqual([by[p]["state"] for p in (10, 30, 40)], ["idle", "working", "working"])
            rows[2]["active"] = False
            self.assertEqual({n["pid"]: n["state"] for n in crew.scan(rows, lambda r: None, now=5010)}[40], "working")
            self.assertEqual({n["pid"]: n["state"] for n in crew.scan(rows, lambda r: None, now=5040)}[40], "idle")
            self.assertEqual({n["pid"]: n["state"] for n in crew.scan(rows, lambda r: "permission", now=5040)}[40], "waiting")


class ClaudeAccountTest(FakeHome):
    def setUp(self):
        super().setUp()
        self.claude = __import__("agents").get("claude")
        (self.home / ".claude.json").write_text(json.dumps(dict(
            oauthAccount=dict(accountUuid="acc-1", emailAddress="you@example.com", organizationType="claude_max"),
            cachedUsageUtilization=dict(fetchedAtMs=1700000000000, accountUuid="acc-1", utilization=dict(
                five_hour=dict(utilization=40, resets_at="2026-12-24T13:00:00+00:00"), seven_day=dict(utilization=10, resets_at=None), limits=[])))))

    def test_account_and_limits(self):
        self.assertEqual(self.claude.about(self.row, None)["account"], dict(id="acc-1", label="you@example.com", plan="Max"))
        found = self.claude.limits()
        self.assertEqual([(w["title"], w["used"]) for w in found["windows"]], [("5 hours", 40), ("Week", 10)])

    def test_sessions_of_the_app(self):
        folder = self.home / "Library/Application Support/Claude/claude-code-sessions/acc-2/org"
        folder.mkdir(parents=True)
        for name, origin in (("child", dict(sessionId="local_boss")), ("copy", dict(sessionId="local_boss", userFork=True))):
            (folder / ("local_%s.json" % name)).write_text(json.dumps(dict(cliSessionId="cli-" + name, title=name.title(), spawnedFrom=origin)))
        from agents.base import Ref
        with patch("agents.claude.sys.platform", "darwin"):
            found = self.claude.about(self.row, Ref("claude", "cli-child"))
            self.assertEqual((found["title"], found["boss"], found["aliases"]), ("Child", "desktop:local_boss", ["desktop:local_child"]))
            self.assertEqual(found["account"], dict(id="acc-2", label="", plan=""))
            self.assertEqual(self.claude.about(self.row, Ref("claude", "cli-copy"))["boss"], "")


class CodexLimitsTest(FakeHome):
    def test_newest_session_that_has_them(self):
        folder = self.home / ".codex/sessions/2026/12/24"
        folder.mkdir(parents=True)
        (folder / "rollout-1.jsonl").write_text("\n".join(json.dumps(r) for r in (
            dict(type="event_msg", timestamp="2026-12-24T10:00:00Z", payload=dict(type="token_count", rate_limits=dict(
                plan_type="plus", primary=dict(used_percent=70, window_minutes=300, resets_at=99), secondary=dict(used_percent=5, window_minutes=10080)))),
            dict(type="event_msg", payload=dict(type="agent_message", message="hi")))) + "\n")
        found = __import__("agents").get("codex").limits()
        self.assertEqual((found["plan"], [(w["title"], w["used"]) for w in found["windows"]]), ("Plus", [("5 hours", 70), ("Week", 5)]))


SHELF = dict(computers=[
    dict(name="Studio", os="macos", glasses=[dict(kind="claude", account="you@example.com", plan="Max", fetched_at="2026-12-24T10:00:00Z", windows=[
        dict(title="5 hours", percent_left=80, resets_at=None, window_minutes=300), dict(title="Week", percent_left=12.5, resets_at="2030-01-01T00:00:00Z")]),
        dict(kind="gemini", installed=False, windows=[])]),
    dict(name="Tower", os="linux", glasses=[dict(kind="antigravity", account="b@example.com", windows=[dict(title="Week", percent_left=0)])])])


class LimitsTest(CrewCase):
    def answer(self, payload):
        class Answer(io.BytesIO):
            pass
        return patch.object(limits._open, "open", return_value=Answer(json.dumps(payload).encode()))

    def test_connecting_juice(self):
        with self.answer(SHELF):
            self.assertEqual(limits.connect("100.64.0.1:8980", "juk_0123456789")["computers"], ["Studio", "Tower"])
        self.assertEqual(limits.link(), dict(connected=True, url="http://100.64.0.1:8980", error=""))
        self.assertNotIn("juk_", json.dumps(crew.tree()))
        limits.connect("", "")
        self.assertFalse(limits.link()["connected"])
        for url in ("http://example.com", "ftp://100.64.0.1", "http://100.64.0.1/path", "http://u:p@100.64.0.1"):
            with self.assertRaises(Refused):
                limits.connect(url, "juk_0123456789")
        with patch.object(limits._open, "open", side_effect=urllib.error.HTTPError("u", 401, "no", {}, None)), self.assertRaisesRegex(Refused, "accept the key"):
            limits.connect("http://100.64.0.1:8980", "juk_0123456789")

    def test_the_tightest_window_of_the_right_account(self):
        with self.answer(SHELF):
            limits.connect("http://100.64.0.1:8980", "juk_0123456789")
        devices = [dict(id="a", name="studio.local", os="mac", glasses=[], accounts={"acc-1": "you@example.com"}),
                   dict(id="b", name="box", os="linux", glasses=[dict(agent="codex", account="", plan="Plus", at=time.time(), source="cli", error="",
                                                                       windows=[dict(title="Week", minutes=10080, left=3, resets_at=time.time() - 5)])], accounts={})]
        limits.settle(devices)
        self.assertEqual([d["name"] for d in devices], ["Studio", "Tower"])
        crew.rename("  My   box ")
        self.assertEqual(crew.device()["name"], "My box")
        crew.rename("")
        account, limit = limits.of(dict(agent="claude", device="a", account=dict(id="acc-1")), devices)
        self.assertEqual((account["label"], account["plan"], limit["left"], limit["window"]), ("you@example.com", "Max", 12.5, "Week"))
        # The same account on another computer: the same limit.
        self.assertEqual(limits.of(dict(agent="claude", device="b", account=dict(id="acc-1")), devices)[1]["left"], 12.5)
        # An account nobody can name must not borrow somebody else's limit.
        self.assertEqual(limits.of(dict(agent="claude", device="a", account=dict(id="acc-9")), devices), (dict(id="acc-9", label="", plan=""), None))
        limits.rename("acc-9", "You@example.com")
        self.assertEqual(limits.of(dict(agent="claude", device="a", account=dict(id="acc-9")), devices)[1]["left"], 12.5)
        # A window whose reset has passed is full again.
        self.assertEqual(limits.of(dict(agent="codex", device="b", account={}), devices)[1]["left"], 100)
        self.assertEqual(limits.of(dict(agent="agy", device="b", account={}), devices)[0]["label"], "b@example.com")

    def test_what_a_command_line_says(self):
        codex, agy, claude = (agents.get(i) for i in ("codex", "agy", "claude"))
        line = ["-c", 'sandbox_mode="danger-full-access"', "exec", "-m", "gpt-6.3-astra", "-"]
        self.assertEqual((codex.mode(line), codex.told(line)["model"]), ("headless", "gpt-6.3-astra"))
        self.assertEqual((codex.mode(["-c", "exec"]), codex.mode(["resume", "--last"])), ("interactive", "interactive"))
        self.assertEqual(agy.told(["--model", "gemini-4-neon-xhigh", "-p", "hi"]), dict(model="gemini-4-neon", effort="xhigh"))
        self.assertEqual(claude.told(["-p", "--model=claude-opus-5-6", "--effort", "high"]), dict(model="claude-opus-5-6", effort="high"))
        self.assertEqual(claude.told(["--model"]), {})

    def test_antigravity_is_asked_for_its_limit_by_the_service_only(self):
        agy = agents.get("agy")
        said = dict(command=dict(data=dict(groups=[dict(name="Other models", buckets=[]), dict(name="Gemini Models", buckets=[
            dict(window="weekly", remaining_fraction=0.68, reset_time="2030-01-02T00:00:00Z"), dict(window="5h", remaining_fraction=0.99, reset_time=None),
            dict(window="5h", remaining_fraction=0.1, disabled=True)])])))
        windows = agy._windows(said)
        self.assertEqual([(w["title"], round(w["used"]), w["resets_at"] > 0) for w in windows], [("Week", 32, True), ("5 hours", 1, False)])
        with patch.object(agy, "which", return_value="/x/agy"), patch.object(agy, "_ask") as ask:
            self.assertIsNone(agy.limits())
            ask.assert_not_called()


if __name__ == "__main__":
    unittest.main()
