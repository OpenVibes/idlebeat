package dev.openvibes.idlebeat

import org.json.JSONArray
import org.json.JSONObject

/** One agent CLI process on a server, as `/api/sessions` describes it. */
data class Session(
    val pid: Int,
    val provider: String,
    val cwd: String,
    val age: Long,
    val terminal: String,
    val sandboxed: Boolean,
    val where: String,
    val mode: String,
    val cpu: Double,
    val rss: Long,
    val active: Boolean,
    val tmux: String,
    val managed: Boolean,
    val prompt: String,
    val subagents: Int,
    /** Claude Code's own status: busy, idle, or something that means it waits for you. Empty for the other CLIs. */
    val status: String,
)

data class InboxItem(
    val id: String,
    val kind: String,      // file | note
    val name: String,
    val size: Long,
    val mime: String,
    val note: String,
    val source: String,
    val sender: String,
    val created: Double,
    val seen: Boolean,
    val url: String,
)

data class Dashboard(
    val host: String,
    val account: String,
    val role: String,
    val home: String,
    val version: String,
    val tools: List<String>,
    val sessions: List<Session>,
    val unseen: Int,
    val newest: InboxItem?,
) {
    val operator get() = role == "operator"
}

data class Message(
    val role: String,      // user | agent | tool | note
    val text: String,
    val at: Double,
    val queued: Boolean = false,
    val subagent: String = "",
    val kind: String = "",
)

data class Subagent(
    val id: String,
    val description: String,
    val type: String,
    val model: String,
    val status: String,
    val background: Boolean,
    val prompt: String,
    val at: Double,
    val last: Double,
)

data class Conversation(
    val provider: String,
    val name: String,
    val session: String,
    val status: String,
    val title: String,
    val messages: List<Message>,
    val subagents: List<Subagent>,
    val limit: String,
    val partial: Boolean,
    val canFork: Boolean,
)

data class Event(
    val seq: Long,
    val at: Double,
    val kind: String,      // started finished waiting limit ended file note
    val pid: Int,
    val provider: String,
    val cwd: String,
    val tmux: String,
    val title: String,
    val text: String,
    val name: String,
    val itemId: String,
)

data class Feed(val boot: String, val seq: Long, val events: List<Event>)

private fun JSONObject.str(key: String) = if (isNull(key)) "" else optString(key, "")

private fun JSONArray?.objects(): List<JSONObject> =
    if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }

object Parse {
    fun session(o: JSONObject) = Session(
        pid = o.optInt("pid"),
        provider = o.str("provider"),
        cwd = o.str("cwd"),
        age = o.optLong("age"),
        terminal = o.str("terminal"),
        sandboxed = o.optBoolean("sandboxed"),
        where = o.str("where"),
        mode = o.str("mode"),
        cpu = o.optDouble("cpu", 0.0).let { if (it.isNaN()) 0.0 else it },
        rss = o.optLong("rss"),
        active = o.optBoolean("active"),
        tmux = o.str("tmux"),
        managed = o.optBoolean("managed"),
        prompt = o.str("prompt"),
        subagents = o.optInt("subagents"),
        status = o.str("status"),
    )

    fun item(o: JSONObject) = InboxItem(
        id = o.str("id"), kind = o.str("kind"), name = o.str("name"), size = o.optLong("size"),
        mime = o.str("mime"), note = o.str("note"), source = o.str("source"), sender = o.str("sender"),
        created = o.optDouble("created", 0.0), seen = o.optBoolean("seen"), url = o.str("url"),
    )

    fun dashboard(o: JSONObject): Dashboard {
        val inbox = o.optJSONObject("inbox")
        val tools = o.optJSONArray("tools")
        return Dashboard(
            host = o.str("host"), account = o.str("account"), role = o.str("role"), home = o.str("home"),
            version = o.str("version"),
            tools = if (tools == null) emptyList() else (0 until tools.length()).map { tools.optString(it) },
            sessions = o.optJSONArray("sessions").objects().map(::session),
            unseen = inbox?.optInt("unseen") ?: 0,
            newest = inbox?.optJSONObject("newest")?.let(::item),
        )
    }

    fun conversation(o: JSONObject) = Conversation(
        provider = o.str("provider"), name = o.str("name"), session = o.str("session"), status = o.str("status"),
        title = o.str("title"),
        messages = o.optJSONArray("messages").objects().map {
            Message(it.str("role"), it.str("text"), it.optDouble("at", 0.0), it.optBoolean("queued"),
                it.str("subagent"), it.str("kind"))
        },
        subagents = o.optJSONArray("subagents").objects().map {
            Subagent(it.str("id"), it.str("description"), it.str("type"), it.str("model"), it.str("status"),
                it.optBoolean("background"), it.str("prompt"), it.optDouble("at", 0.0), it.optDouble("last", 0.0))
        },
        limit = o.str("limit"), partial = o.optBoolean("partial"), canFork = o.optBoolean("can_fork"),
    )

    fun inbox(o: JSONObject) = o.optJSONArray("items").objects().map(::item)

    fun feed(o: JSONObject) = Feed(
        boot = o.str("boot"), seq = o.optLong("seq"),
        events = o.optJSONArray("events").objects().map {
            Event(it.optLong("seq"), it.optDouble("at", 0.0), it.str("kind"), it.optInt("pid"), it.str("provider"),
                it.str("cwd"), it.str("tmux"), it.str("title"), it.str("text"), it.str("name"), it.str("id"))
        },
    )
}
