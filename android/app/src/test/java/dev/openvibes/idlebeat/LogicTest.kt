package dev.openvibes.idlebeat

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LogicTest {
    private fun session(pid: Int = 1, active: Boolean = false, status: String = "", cwd: String = "/home/u/app", age: Long = 10) =
        Session(pid, "claude", cwd, age = age, where = "tmux", active = active, tmux = "claude-aaaaaa", managed = true, status = status)

    @Test fun serverAddresses() {
        assertEquals("http://100.64.0.1:8840/", serverUrl("100.64.0.1"))
        assertEquals("http://100.100.1.2:9000/", serverUrl(" http://100.100.1.2:9000/ "))
        assertNull(serverUrl("192.168.1.7"))                 // LAN: not a tailnet address
        assertNull(serverUrl("100.128.0.1"))
        assertNull(serverUrl("100.64.0.1@evil.com"))
        assertNull(serverUrl("100.64.0.1/path"))
        assertNull(serverUrl("ftp://100.64.0.1"))
        assertEquals("http://10.0.2.2:8841/", serverUrl("10.0.2.2:8841", anyHost = true))
    }

    @Test fun pairingLinks() {
        val p = pairing("idlebeat://add?server=http%3A%2F%2F100.64.0.1%3A8840%2F&name=box&key=abcdefghijklmnop")!!
        assertEquals(Pairing("http://100.64.0.1:8840/", "box", "abcdefghijklmnop"), p)
        assertNull(pairing("idlebeat://add?server=http%3A%2F%2F1.2.3.4%2F&key=abcdefghijklmnop"))
        assertNull(pairing("https://example.com/add?server=100.64.0.1&key=abcdefghijklmnop"))
        assertNull(pairing("idlebeat://add?server=100.64.0.1&key=short"))
    }

    @Test fun pulseHoldsWorkingAndTrustsClaude() {
        val p = Pulse(hold = 20_000)
        assertEquals(State.WORKING, p.state(session(active = true), 0))
        assertEquals(State.WORKING, p.state(session(), 15_000))
        assertEquals(State.IDLE, p.state(session(), 25_000))
        assertEquals(State.WAITING, p.state(session(status = "waiting"), 30_000))
        assertEquals(State.IDLE, p.state(session(active = true, status = "idle"), 31_000))
        assertEquals(State.WORKING, p.state(session(status = "busy"), 32_000))
    }

    @Test fun groupsNewestFolderFirst() {
        val g = groupByFolder(listOf(session(1, cwd = "/a", age = 500), session(2, cwd = "/b", age = 5), session(3, cwd = "/a", age = 50)))
        assertEquals(listOf("/b", "/a"), g.map { it.folder })
        assertEquals(listOf(3, 1), g[1].sessions.map { it.pid })
    }

    @Test fun formats() {
        assertEquals("~/Desktop/app", tilde("/home/u/Desktop/app", "/home/u"))
        assertEquals("/home/uu/x", tilde("/home/uu/x", "/home/u"))
        assertEquals("3h 12m", duration(3 * 3600 + 12 * 60))
        assertEquals("412 MB", bytes(412_000_000))
        assertEquals("48.2 KB", bytes(48_213))
        assertEquals("4m ago", ago(1000.0, 1000.0 + 240))
    }

    @Test fun markdownSubset() {
        val b = blocks("Plan:\n- a token bucket\n- `429` with **Retry-After**\n\n```\ncode\n```\n2. second")
        assertEquals(Block.Para("Plan:"), b[0])
        assertEquals(Block.Bullet("a token bucket", "•"), b[1])
        assertEquals(Block.Code("code"), b[3])
        assertEquals(Block.Bullet("second", "2."), b[4])
        assertEquals(listOf(Span.CODE to "429", Span.PLAIN to " with ", Span.BOLD to "Retry-After"), spans("`429` with **Retry-After**"))
        assertEquals("2 * 3 = 6", spans("2 * 3 = 6").joinToString("") { it.second })
        assertEquals("Done: 18 pass", plainText("Done: **18 pass**"))
    }

    @Test fun toolCallsFoldIntoSteps() {
        val items = chatItems(listOf(Message("user", "hi", 0.0), Message("tool", "Read: a", 0.0), Message("tool", "Grep: b", 0.0), Message("agent", "ok", 0.0)))
        assertEquals(3, items.size)
        assertEquals(2, (items[1] as ChatItem.Steps).steps.size)
    }

    @Test fun alerts() {
        val e = Event(1, 0.0, "finished", 7, "codex", "/home/u/orbit-api", "codex-1", "", "All **green**", "", "")
        val a = alertFor(e, "Box")!!
        assertEquals("Codex finished in orbit-api", a.title)
        assertEquals("All green", a.body)
        assertTrue(a.canReply)
        assertEquals(CH_LIMIT, alertFor(e.copy(kind = "limit"), "Box")!!.channel)
        assertNull(alertFor(e.copy(kind = "mystery"), "Box"))
    }

    @Test fun parsesTheApi() {
        val d = Parse.dashboard(JSONObject("""{"host":"h","role":"operator","tools":["claude"],"sessions":[{"pid":3,"provider":"claude","cwd":"/w","status":"busy"}],"inbox":{"unseen":2,"newest":null}}"""))
        assertTrue(d.operator)
        assertEquals("busy", d.sessions[0].status)
        assertEquals(2, d.unseen)
        val f = Parse.feed(JSONObject("""{"boot":"b","seq":4,"events":[{"seq":4,"kind":"file","id":"abc","name":"x.png","text":"n"}]}"""))
        assertEquals("abc", f.events[0].itemId)
    }

    // ------------------------------------------------------------ models and effort levels

    private val offer = Offer(
        models = listOf(
            ModelInfo("opus", "Opus", efforts = listOf("low", "high", "max"), window = 1_000_000),
            ModelInfo("haiku", "Haiku"),
            ModelInfo("free/pickle", "Pickle", "free"),
        ),
        efforts = listOf("low", "high", "max"), model = "opus", effort = "high",
    )

    @Test fun effortFollowsTheModel() {
        assertEquals(listOf("low", "high", "max"), effortsFor(offer, "", null))        // the default model
        assertEquals(emptyList<String>(), effortsFor(offer, "haiku", null))
        assertEquals(listOf("low", "high", "max"), effortsFor(offer, "typed-by-hand", null))
        assertEquals(emptyList<String>(), effortsFor(offer, null, Now("haiku", "Haiku", "")))
        assertEquals(listOf("low", "high", "max"), effortsFor(offer.copy(model = ""), "", null))   // a default nobody knows
        assertEquals("high", usualEffort(offer, "", null))
        assertEquals("", usualEffort(offer, "typed-by-hand", null))
        // What the CLI is set to wins over what the model comes with.
        val set = Offer(listOf(ModelInfo("a", "A", efforts = listOf("low"), defaultEffort = "low"), ModelInfo("b", "B", defaultEffort = "low")), model = "a", effort = "max")
        assertEquals("max", usualEffort(set, "", null))
        assertEquals("low", usualEffort(set, "b", null))
    }

    @Test fun onlyWhatChangesIsSent() {
        val now = Now("opus", "Opus", "high")
        assertEquals(Choice(null, null), settled(offer, null, null, now))              // left as it is
        assertEquals(Choice(null, "max"), settled(offer, null, "max", now))
        assertEquals(Choice("haiku", ""), settled(offer, "haiku", null, now))          // Haiku has no levels
        assertEquals(Choice("opus", ""), settled(offer, "opus", "ultra", null))        // a level it doesn't have
        assertEquals(Choice("", ""), settled(offer, "", "", null))
        assertEquals(Choice("", ""), settled(Offer(), "", "", null))                   // an older server: nothing known
    }

    @Test fun agentsWithoutAColour() {
        assertEquals(0xf08a5dL, rgb("#f08a5d"))
        assertNull(rgb(""))
        assertNull(rgb("#zzzzzz"))
        assertEquals("Qwen", knownAgent("qwen").name)
        assertEquals("", knownAgent("").name)
    }

    @Test fun modelsAreFoundAndGrouped() {
        assertEquals(listOf("", "free"), modelGroups(offer.models, "").map { it.first })
        assertEquals(listOf("free/pickle"), modelGroups(offer.models, "FREE").flatMap { it.second }.map { it.id })
        assertEquals("Opus · high", modelWords("Opus", "high"))
        assertEquals("Opus", modelWords("Opus", ""))
    }

    // ------------------------------------------------------------ sessions, running and earlier

    private val claude = Agent("claude", "Claude Code", resume = true, fork = true)
    private val codex = Agent("codex", "Codex", resume = true)
    private fun past(why: String = "", resume: Boolean = true) = Past("claude:abc", "claude", "abc", "/w", "Title", "asked", 100.0, false, "opus", "Opus",
        "high", Usage(5000, 1_000_000, 1), 0, resume, true, why)

    @Test fun waysToCarryOn() {
        val old = subjectOf(Ref(key = "claude:abc"), null, past(), null)!!
        assertEquals(listOf(Way.RESUME, Way.FORK, Way.HANDOFF), waysTo(claude, old))
        assertEquals(listOf(Way.HANDOFF), waysTo(codex, old))
        val lost = subjectOf(Ref(key = "claude:abc"), null, past(why = "Its folder is gone", resume = false), null)!!
        assertEquals(listOf(Way.HANDOFF), waysTo(claude, lost))
        val running = subjectOf(Ref(1), session().copy(session = "abc"), null, null)!!
        assertEquals(listOf(Way.FORK, Way.HANDOFF), waysTo(claude, running))          // it's running: nothing to reopen
        assertEquals(listOf(Way.HANDOFF), waysTo(claude, subjectOf(Ref(1), session(), null, null)!!))
        assertNull(subjectOf(Ref(1), null, null, null))
    }

    @Test fun contextAndDays() {
        assertEquals("1.5k of 1M tokens", contextWords(Usage(1500, 1_000_000, 0)))
        assertEquals("258k tokens", contextWords(Usage(258_400)))
        assertEquals("", contextWords(Usage()))
        val utc = java.time.ZoneId.of("UTC")
        val today = java.time.LocalDate.of(2026, 12, 10)
        fun at(day: Int) = java.time.LocalDate.of(2026, 12, day).atTime(9, 0).atZone(utc).toEpochSecond().toDouble()
        assertEquals("Today", dayOf(at(10), today, utc))
        assertEquals("Yesterday", dayOf(at(9), today, utc))
        assertEquals("December 2026", dayOf(at(1), today, utc))
    }

    @Test fun parsesWhat060Added() {
        val d = Parse.dashboard(JSONObject("""{"host":"h","role":"operator","agents":[{"id":"aider","name":"Aider","color":"#8fd3ff","custom":true,"installed":true}],
            "sessions":[{"pid":3,"provider":"aider","cwd":"/w","model_name":"Sonnet","context":{"used":10,"window":100,"percent":10},"can_switch":true}],
            "jobs":[{"id":"j","status":"running","stage":"Reading","provider":"aider","before":9}]}"""))
        assertEquals("Aider", d.agent("aider").name)
        assertEquals("Codex", d.agent("codex").name)                                  // not on this server: still has its name
        assertEquals(Usage(10, 100, 10), d.sessions[0].context)
        assertTrue(d.sessions[0].canSwitch)
        assertEquals("Reading", d.jobs[0].stage)
        val c = Parse.catalog(JSONObject("""{"agents":[{"id":"aider","name":"Aider","installed":true,"models":[{"id":"m","name":"M","efforts":["low"]}],
            "default":{"model":"m","effort":"low"},"spec":{"name":"Aider","models":["m","n"]}}],"presets":[{"name":"Goose","command":"goose session"}],"can_add":true}"""))
        assertEquals("m", c.offers["aider"]!!.model)
        assertEquals("m, n", c.offers["aider"]!!.spec!!["models"])
        assertEquals("goose session", c.presets[0]["command"])
        val h = Parse.history(JSONObject("""{"items":[{"key":"claude:a","provider":"claude","resume":true,"why":""}],"total":1,"counts":{"claude":1},"hidden":2,"more":false}"""))
        assertEquals(mapOf("claude" to 1), h.counts)
        assertTrue(h.items[0].resume)
    }

    @Test fun olderServersStillWork() {
        val d = Parse.dashboard(JSONObject("""{"host":"h","role":"operator","tools":["claude"],"sessions":[]}"""))
        assertEquals(listOf("claude"), d.installed.map { it.id })
        assertTrue(d.agents.none { it.summarise })
    }

    private val someone = Node("a", state = "working")

    @Test fun hierarchyIsDrawnTeamsFirst() {
        val nodes = listOf(Node("alone"), Node("m"), Node("lead", "m"), Node("w1", "lead"), Node("w2", "lead"), Node("last", "m"), Node("sub", "last", inside = true))
        val crew = Crew(emptyList(), nodes, false, "", "")
        val rows = twigs(crew)
        assertEquals(listOf("m", "lead", "w1", "w2", "last", "sub", "alone"), rows.map { it.node.id })
        assertEquals(listOf(0, 1, 2, 2, 1, 2, 0), rows.map { it.depth })
        assertEquals(listOf(true), rows[2].rails)        // the manager's line goes on past the lead's workers
        assertEquals(listOf(false), rows[5].rails)       // but not below its last one
        assertEquals(listOf("m", "last", "sub", "alone"), twigs(crew, setOf("lead")).map { it.node.id }.filter { it != "lead" })
        assertEquals(listOf("Manager", "Lead", "Worker", "Worker", "Subagent", ""), listOf("m", "lead", "w1", "last", "sub", "alone").map { roleOf(crew.node(it)!!, crew) })
    }

    @Test fun hierarchyStates() {
        val empty = Limit(0.0, "Week", 0.0, false, true, 0.0, listOf(LimitWindow("Week", 0.0, 0.0)))
        assertEquals("Working", stateWords(someone.copy(limit = empty)))
        assertEquals("Out of limit", stateWords(someone.copy(state = "idle", limit = empty)))
        assertEquals("Idle", stateWords(someone.copy(state = "idle", limit = empty.copy(old = true))))
        assertEquals("Down", stateWords(someone.copy(state = "down", limit = empty)))
        assertEquals("Offline", stateWords(someone.copy(state = "offline")))
        assertEquals("No word", stateWords(someone.copy(state = "offline", kept = true)))
    }

    @Test
    fun `agents that are there by their own word`() {
        val crew = CrewParse.crew(JSONObject("""{"nodes":[{"id":"kept:a1.web","name":"Web app","state":"working","kept":true,"heard":1700000000.5,
            "limit":{"left":40,"window":"Week","source":"agent","windows":[{"title":"Week","left":40,"resets_at":0}]}},{"id":"tmux:x","state":"idle"}]}"""))
        val web = crew.nodes[0]
        assertEquals(listOf(true, 1700000000.5, true, false), listOf(web.kept, web.heard, web.limit!!.told, web.limit!!.juice))
        assertEquals(listOf(false, 0.0), listOf(crew.nodes[1].kept, crew.nodes[1].heard))
        assertEquals("Another account (733d)", accountWords(someone.copy(accountId = "733d300f")))
        assertEquals(listOf("in 1 min", "in 45 min", "in 5 h", "in 3 days"), listOf(5.0, 2700.0, 18000.0, 260000.0).map { until(it, 0.0) })
    }

    @Test fun hierarchyFromJson() {
        val crew = CrewParse.crew(org.json.JSONObject("""{"devices":[{"id":"d1","name":"Tower","os":"linux","online":true,"glasses":[{"agent":"codex","plan":"Plus","left":13,
            "window":"Week","source":"cli","windows":[{"title":"Week","left":13,"resets_at":99}]},{"agent":"agy","windows":[]}]}],
            "nodes":[{"id":"x","boss":"","kind":"session","agent":"codex","state":"idle","device":"d1","local":true,"pid":7,"account":{"id":"","label":"a@b.c","plan":"Plus"},"limit":null}],
            "juice":{"connected":false}}"""))
        assertEquals(13.0, crew.computers[0].pots[0].limit!!.left, 0.0)
        assertEquals(null, crew.computers[0].pots[1].limit)
        assertEquals("a@b.c · Plus", accountWords(crew.nodes[0]))
        assertEquals(1, crew.nodes.count { it.local && it.pid == 7 })
    }

    @Test fun downIsAnAlert() {
        val e = Event(1, 0.0, "down", 0, "agy", "/x", "", "Settings page", "It stopped without saying it was done.", "", "")
        assertEquals(Alert("Settings page went down", "It stopped without saying it was done.", CH_DOWN, false), alertFor(e, "Tower"))
    }

    @Test fun chartPutsABossAboveTheMiddle() {
        val nodes = listOf(Node("m"), Node("lead", "m"), Node("w1", "lead"), Node("w2", "lead"), Node("w3", "lead"), Node("solo", "m"))
        val crew = Crew(emptyList(), nodes, false, "", "")
        val seats = seats(crew, nodes[0])
        assertEquals(listOf("m" to 2.5f, "lead" to 1.5f, "w1" to .5f, "w2" to 1.5f, "w3" to 2.5f, "solo" to 3.5f), seats.map { it.node.id to it.x })
        assertEquals(listOf(-1, 0, 1, 1, 1, 0), seats.map { it.boss })
        assertEquals(4f, width(seats))
        val small = seats(crew, nodes[0], folded = setOf("lead"))
        assertEquals(listOf(0, 0, 3, 0), small.map { it.more })
        assertEquals(2f, width(small))
    }

    @Test fun chartFoldsManyFinishedHelpers() {
        val nodes = listOf(Node("m")) + (1..12).map { Node("h$it", "m", state = "done", inside = true) } + Node("busy", "m", state = "working")
        val crew = Crew(emptyList(), nodes, false, "", "")
        val seats = seats(crew, nodes[0])
        assertEquals(10, seats.single { it.more > 0 }.more)
        assertEquals(5, seats.size)   // the boss, two of the finished ones, the busy one, and the fold
        assertEquals(14, seats(crew, nodes[0], unfolded = setOf("m")).size)
    }

    @Test fun marksFollowTheModel() {
        fun mark(agent: String, model: String) = markOf(Node("x", agent = agent, model = model))?.name
        assertEquals(listOf("Claude", "OpenAI", "Gemini", "Claude", "OpenCode", "DeepSeek", null),
            listOf(mark("claude", ""), mark("codex", "GPT-6.3-Astra"), mark("agy", "Gemini 4 Neon"), mark("agy", "Claude Opus 5.5"), mark("opencode", "Big Pickle"), mark("opencode", "deepseek-v4"), mark("aider", "")))
    }
}
