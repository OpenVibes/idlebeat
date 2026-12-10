package dev.openvibes.idlebeat

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LogicTest {
    private fun session(pid: Int = 1, active: Boolean = false, status: String = "", cwd: String = "/home/u/app", age: Long = 10) =
        Session(pid, "claude", cwd, age, "", false, "tmux", "interactive", 0.0, 0, active, "claude-aaaaaa", true, "", 0, status)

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
}
