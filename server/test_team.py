"""Agents that keep their own part of the hierarchy through MCP, from a computer nothing reports from."""
import json
import time
from unittest.mock import patch

import crew
import events
import state
import team
from launch import Refused
from test_crew import CrewCase, node

ME = "claude:11112222-3333-4444-5555-666677778888"


class TeamCase(CrewCase):
    def build(self, *agents, **me):
        return team.build(dict(manager=dict(dict(id=ME, name="Ship it", computer="Mac", agent="claude", model="claude-opus-5-6"), **me), agents=list(agents)))

    def id(self, name):
        return self.shown()[name]["id"]

    def later(self, minutes):
        """The same moment for everything, some time from now."""
        now = time.time() + minutes * 60
        for p in (patch.object(crew.time, "time", return_value=now),):
            p.start()
            self.addCleanup(p.stop)
        crew.follow(now)
        return now

    def reported(self, *nodes, now=None):
        crew.received(dict(device=dict(id="0123abcd", name="Mac", os="mac", host="Mayas-MacBook"), nodes=list(nodes), glasses=[
            dict(agent="claude", account="maya@example.com", plan="Max", at=time.time() - 9999, windows=[dict(title="Week", left=70, resets_at=0)])], accounts={}), now=now)


class BuildTest(TeamCase):
    def test_a_whole_team_in_one_call(self):
        text = self.build(dict(id="web", name="Web app", role="Lead", agent="Claude Code", model="claude-sonnet-5-6", state="working"),
                          dict(name="The map", reports_to="web", agent="antigravity", model="Gemini 4 Neon", computer="Tower"),
                          dict(name="API docs", agent="codex", progress="Reading the routes"))
        found = self.shown()
        self.assertEqual((found["Ship it"]["id"], found["Ship it"]["state"], found["Ship it"]["model"], found["Ship it"]["boss"]), (ME, "working", "Opus 5.6", ""))
        self.assertEqual((found["Web app"]["boss"], found["Web app"]["role"], found["Web app"]["model"], found["Web app"]["state"]), (ME, "Lead", "Sonnet 5.6", "working"))
        self.assertEqual((found["The map"]["boss"], found["The map"]["agent"], found["The map"]["state"]), (found["Web app"]["id"], "agy", "starting"))
        self.assertEqual(found["API docs"]["note"], "Reading the routes")
        computers = {d["id"]: d for d in crew.tree()["devices"]}
        self.assertEqual([computers[found[n]["device"]]["name"] for n in ("Ship it", "Web app", "The map")], ["Mac", "Mac", "Tower"])
        self.assertTrue(computers[found["Web app"]["device"]]["online"])   # no app reports from there, its agents do
        for n in found.values():
            self.assertIn("id=" + n["id"], text)

    def test_building_again_updates_and_adds(self):
        self.build(dict(id="web", name="Web app", state="working"), dict(id="docs", name="Docs"))
        first = self.id("Web app")
        self.build(dict(id="web", name="Web app", progress="Half way"), dict(id="tests", name="Tests", reports_to="Web app"))
        found = self.shown()
        self.assertEqual(set(found), {"Ship it", "Web app", "Docs", "Tests"})
        self.assertEqual((found["Web app"]["id"], found["Web app"]["state"], found["Web app"]["note"], found["Tests"]["boss"]), (first, "working", "Half way", first))

    def test_two_managers_can_use_the_same_short_id(self):
        self.build(dict(id="web", name="One"))
        self.build(dict(id="web", name="Two"), id=ME[:-1] + "9", name="Other")
        self.assertNotEqual(self.id("One"), self.id("Two"))
        with self.assertRaises(Refused) as e:
            team.update(dict(agents=[dict(id="web", state="working")]))
        self.assertIn(self.id("Two"), e.exception.why)
        team.update(dict(manager=ME, agents=[dict(id="web", state="working")]))
        self.assertEqual((self.shown()["One"]["state"], self.shown()["Two"]["state"]), ("working", "starting"))

    def test_a_lead_builds_its_own_team(self):
        self.build(dict(id="web", name="Web app"))
        mine = self.id("Web app")
        team.build(dict(manager=dict(id=mine, name="Web app", computer="Mac", runs_as="codex:thread-77"), agents=[dict(name="Map")]))
        found = self.shown()
        self.assertEqual((found["Map"]["boss"], found["Web app"]["boss"], found["Web app"]["state"], len(found)), (mine, ME, "starting", 3))
        self.reported(node("codex:thread-77", "working", name="codex session"))
        self.assertEqual((len(self.shown()), self.shown()["Web app"]["state"]), (3, "working"))

    def test_a_manager_without_an_id_of_its_own(self):
        for made_up in ("night-7", "night-7", "night-8"):
            team.build(dict(manager=dict(id=made_up, name="Night shift", computer="Attic"), agents=[]))
        self.assertEqual(len(crew.records()), 2)

    def test_nobody_makes_up_a_session_id(self):
        for bad in (dict(), dict(id="claude:$CLAUDE_CODE_SESSION_ID"), dict(id="claude:mood-manager-1"), dict(id="night-7", agent="Claude Code"), dict(id="codex:x1", agent="codex")):
            with self.assertRaises(Refused, msg=str(bad)) as e:
                team.build(dict(manager=dict(dict(name="Manager", computer="Attic"), **bad)))
        self.assertIn("echo $CODEX_THREAD_ID", e.exception.why)
        given = e.exception.why.split()[-1]
        team.build(dict(manager=dict(id=given, name="No shell", computer="Attic", agent="codex")))
        team.build(dict(manager=dict(id=self.id("No shell"), name="No shell", computer="Attic", agent="codex")))   # the id it was given back
        self.assertEqual(len(crew.records()), 1)

    def test_a_subagent_has_its_bosss_cli(self):
        self.build(dict(id="look", name="Look", subagent=True), dict(id="job", name="Job"))
        self.assertEqual([self.shown()[n]["agent"] for n in ("Look", "Job")], ["claude", ""])

    def test_what_is_refused_changes_nothing(self):
        bad = [dict(), dict(manager="me"), dict(manager=dict(id="x", name="X")), dict(manager=dict(id="x", name="X", computer="Mac"), agents="all"),
               dict(manager=dict(id="x", name="X", computer="Mac"), agents=[dict(name="A"), dict(name="A")]),
               dict(manager=dict(id="x", name="X", computer="Mac"), agents=[dict(name="A", state="asleep")]),
               dict(manager=dict(id="x", name="X", computer="Mac"), agents=[dict(name="A", reports_to="nobody")]),
               dict(manager=dict(id="x", name="X", computer="Mac"), agents=[dict(name="A", reports_to="B"), dict(name="B", reports_to="A")]),
               dict(manager=dict(id="x", name="X", computer="Mac"), agents=[dict(name="A", task=5)]),
               dict(manager=dict(id="x", name="X", computer="Mac"), agents=[dict(name="A", limit=dict(left="much"))]),
               dict(manager=dict(id="x", name="X", computer="Mac"), agents=[dict(name="..")]),
               dict(manager=dict(name="X", computer="Mac", id="kept:123456.gone"))]
        for args in bad:
            with self.assertRaises(Refused, msg=str(args)):
                team.build(args)
        self.assertEqual(crew.records(), [])


class KeepingTest(TeamCase):
    def test_state_progress_and_the_end(self):
        self.build(dict(id="web", name="Web app"), dict(id="docs", name="Docs"))
        team.update(dict(manager=ME, agents=[dict(id="web", state="waiting", progress="May it install axe?"), dict(id="docs", state="failed", progress="No disk space")]))
        found = self.shown()
        self.assertEqual((found["Web app"]["state"], found["Web app"]["note"], found["Docs"]["state"]), ("waiting", "May it install axe?", "failed"))
        self.assertEqual([(e["kind"], e["title"], e["text"]) for e in events.since(0, events.BOOT)["events"]], [("down", "Docs", "No disk space")])
        team.update(dict(manager=ME, agents=[dict(id="docs", state="working")]))
        self.assertEqual((self.shown()["Docs"]["state"], self.shown()["Docs"]["ended"]), ("working", 0))
        self.assertIn("Web app, Docs", team.done(dict(agent=ME, note="Shipped")))
        team.done(dict(agent=ME, team=True))
        self.assertEqual({n["state"] for n in self.shown().values()}, {"done"})

    def test_silence(self):
        self.build(dict(id="web", name="Web app", state="working", next_word_in=120), dict(id="docs", name="Docs", state="working"), dict(id="ask", name="Question", state="waiting"))
        self.later(40)
        self.assertEqual({k: n["state"] for k, n in self.shown().items()}, {"Ship it": "offline", "Web app": "working", "Docs": "offline", "Question": "waiting"})
        self.assertIn("no word for 40 min", crew.outline())
        self.assertIn("Docs (40 min)", team.check_in(dict(agent=ME)))
        self.assertNotIn("Not heard", team.check_in(dict(agent=ME, team=True, next_word_in=45)))
        self.assertEqual((self.shown()["Docs"]["state"], self.shown()["Question"]["state"]), ("working", "waiting"))

    def test_who_never_speaks_again_went_down(self):
        self.build(dict(id="web", name="Web app", state="working"), dict(id="ask", name="Question", state="idle"))
        self.later(95)
        self.assertEqual({k: n["state"] for k, n in self.shown().items()}, {"Ship it": "down", "Web app": "down", "Question": "idle"})
        self.assertEqual({e["title"]: e["text"] for e in events.since(0, events.BOOT)["events"]}["Web app"], "No word from it for 95 min.")
        team.check_in(dict(agent=ME, progress="Back"))
        self.assertEqual(self.shown()["Ship it"]["state"], "working")
        self.later(13 * 60)
        self.assertEqual(self.shown()["Question"]["state"], "ended")

    def test_moving_and_removing(self):
        self.build(dict(id="web", name="Web app"), dict(id="map", name="Map", reports_to="web"), dict(id="docs", name="Docs", state="done"))
        team.update(dict(manager=ME, agents=[dict(id="map", reports_to="docs")]))
        self.assertEqual(self.shown()["Map"]["boss"], self.id("Docs"))
        with self.assertRaises(Refused):
            team.update(dict(manager=ME, agents=[dict(id="docs", reports_to="map")]))
        team.remove(dict(manager=ME, finished=True))
        self.assertEqual((set(self.shown()), self.shown()["Map"]["boss"]), ({"Ship it", "Web app", "Map"}, ME))
        crew.move(self.id("Map"), "")   # the user's choice
        self.assertIn("The user chose", team.update(dict(manager=ME, agents=[dict(id="map", reports_to="web")])))
        self.assertEqual(self.shown()["Map"]["boss"], "")

    def test_a_limit_an_agent_knows(self):
        self.build(dict(id="web", name="Web app", agent="codex", account="maya@example.com", limit=dict(left=130, window="Week", resets_in=90)))
        n = self.shown()["Web app"]
        self.assertEqual((n["limit"]["left"], n["limit"]["window"], n["limit"]["source"], n["account"]["label"]), (100, "Week", "agent", "maya@example.com"))


class SeenTooTest(TeamCase):
    def test_an_agent_that_is_seen_is_shown_as_it_is_seen(self):
        self.build(dict(id="web", name="Web app"), name="Ship it", role="Manager")
        self.reported(node(ME, "idle", name="Some chat", agent="claude", model="Opus 5.6"))
        found = self.shown()
        self.assertEqual((found["Ship it"]["state"], found["Ship it"]["role"], found["Web app"]["boss"]), ("idle", "Manager", ME))
        self.assertEqual({found[n]["device"] for n in found}, {"0123abcd"})   # "Mac" is the computer that reports

    def test_closing_the_app_leaves_the_team_standing(self):
        self.build(dict(id="web", name="Web app", state="working"))
        self.reported(node(ME, "working", agent="claude"), now=time.time() - 300)
        self.later(1)
        found = crew.tree()
        self.assertEqual({n["state"] for n in found["nodes"]}, {"working"})
        self.assertTrue(next(d for d in found["devices"] if d["name"] == "Mac")["online"])
        boss = next(n for n in found["nodes"] if n["id"] == ME)
        self.assertEqual((boss["account"]["label"], boss["limit"]["old"]), ("maya@example.com", True))   # as the app last saw it

    def test_a_computer_is_known_by_its_hostname(self):
        self.reported()
        self.build(computer="mayas-macbook.local")
        self.assertEqual(self.shown()["Ship it"]["device"], "0123abcd")
        self.assertIn("Mac (Mayas-MacBook)", json.dumps(team.tools()))

    def test_a_job_that_was_planned_first(self):
        self.build(dict(id="tests", name="Tests", task="All of them"))
        crew.add("tmux:job-9", ME, "first line of the prompt", job=True)
        team.update(dict(manager=ME, agents=[dict(id="tests", runs_as="tmux:job-9", state="working")]))
        self.live(node("tmux:job-9@" + crew.here(), "working", name="codex session"))
        found = self.shown()
        self.assertEqual((set(found), found["Tests"]["task"], found["Tests"]["job"]), ({"Ship it", "Tests"}, "All of them", True))
        crew._met.clear()
        self.live(at=time.time() + 60)
        self.assertEqual(self.shown()["Tests"]["state"], "down")   # it is watched, so it needn't say anything

    def test_a_subagent_is_not_shown_twice(self):
        self.build(dict(id="look", name="Look for the bug", subagent=True, state="working"))
        self.assertIn("Look for the bug", self.shown())
        self.reported(node(ME, "working"), node(ME + "/abc", "working", boss=ME, kind="subagent", name="Look for the bug"))
        self.assertEqual([n["kind"] for n in crew.tree()["nodes"] if n["name"] == "Look for the bug"], ["subagent"])

    def test_databases_from_before(self):
        with state.database() as db:
            db.execute("DROP TABLE IF EXISTS crew")
            db.execute("CREATE TABLE crew (id TEXT PRIMARY KEY, aliases TEXT, boss TEXT, name TEXT, role TEXT, task TEXT, note TEXT,"
                       " last TEXT, created REAL, ended REAL DEFAULT 0, result TEXT DEFAULT '', job INTEGER DEFAULT 0, pinned INTEGER DEFAULT 0)")
            db.execute("INSERT INTO crew (id, aliases, boss, name, created) VALUES ('tmux:old@x','[\"tmux:old@x\"]','','Old',?)", (time.time(),))
        self.assertIsNone(crew.records()[0]["said"])
        self.build()
        self.assertEqual(set(self.shown()), {"Old", "Ship it"})


class OverMcpTest(TeamCase):
    def test_with_an_agent_key(self):
        with state.database() as db:
            db.execute("INSERT INTO accounts VALUES ('bots','agent',?)", (state.digest("bots"),))

        def ask(method, **params):
            return json.loads(self.request("/mcp", "bots", dict(jsonrpc="2.0", id=1, method=method, params=params))[1])["result"]

        def tool(which, **args):
            result = ask("tools/call", name=which, arguments=args)
            return result["content"][0]["text"], result.get("isError", False)
        self.assertIn("build_hierarchy", ask("initialize")["instructions"])
        self.assertEqual({t["name"] for t in ask("tools/list")["tools"]} - set(team.TOOLS), {"send_file", "send_note"})
        text, wrong = tool("build_hierarchy", manager=dict(id=ME, name="Ship it", computer="Mac"), agents=[dict(name="Web app")])
        self.assertFalse(wrong)
        self.assertRegex(text, r"(?s)- Ship it \[working\].*\n  - Web app \[starting\]")
        self.assertFalse(tool("update_agents", manager=ME, agents=[dict(id="web-app", state="working")])[1])
        self.assertFalse(tool("check_in", agent=ME)[1])
        self.assertIn("Web app [working]", tool("list_agents", below=ME)[0])
        self.assertEqual(tool("remove_agents", manager=ME, agents=["web-app"]), ("Removed 1 from the tree.", False))
        self.assertTrue(tool("build_hierarchy")[1])
        self.assertTrue(tool("update_agents", agents=[dict(id=5)])[1])
        self.assertEqual(self.request("/api/crew", "bots")[0], 401)   # the key is only good for these tools
