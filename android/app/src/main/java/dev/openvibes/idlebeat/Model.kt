package dev.openvibes.idlebeat

import org.json.JSONArray
import org.json.JSONObject

/** What a request is about: a running session, or one from the history. */
data class Ref(val pid: Int = 0, val key: String = "") {
    val running get() = pid != 0
    override fun toString() = if (running) "pid:$pid" else key
}

/** How much of its context window a session uses, in tokens. `window` is 0 when the server can't tell. */
data class Usage(val used: Long = 0, val window: Long = 0, val percent: Int = 0)

/** An agent CLI, and what Idlebeat can do with it. */
data class Agent(
    val id: String,
    val name: String,
    val short: String = name,
    val vendor: String = "",
    val color: String = "",
    val custom: Boolean = false,
    val installed: Boolean = true,
    val resume: Boolean = false,
    val fork: Boolean = false,
    val switch: Boolean = false,
    val compact: Boolean = false,
    val compactNotes: Boolean = false,
    val summarise: Boolean = false,
)

data class ModelInfo(
    val id: String,
    val name: String,
    val note: String = "",
    val efforts: List<String> = emptyList(),
    val defaultEffort: String = "",
    val window: Long = 0,
)

/** The models and effort levels one agent offers on a server; [model] and [effort] are its own defaults. */
data class Offer(
    val models: List<ModelInfo> = emptyList(),
    val efforts: List<String> = emptyList(),
    val model: String = "",
    val effort: String = "",
    val asking: Boolean = false,   // still waiting for the CLI to say which models it has
    val spec: Spec? = null,        // custom agents only
)

/** A custom agent as its form shows it: plain text per field. The server checks it. */
data class Spec(val fields: Map<String, String> = emptyMap()) {
    operator fun get(key: String) = fields[key].orEmpty()
}

data class Catalog(
    val agents: List<Agent>,
    val offers: Map<String, Offer>,
    val presets: List<Spec>,
    val canAdd: Boolean,
    val folders: List<String> = emptyList(),   // worked in lately, newest first
)

/** An earlier conversation, kept by its CLI on the server. */
data class Past(
    val key: String,
    val provider: String,
    val session: String,
    val cwd: String,
    val title: String,
    val prompt: String,
    val updated: Double,
    val oneShot: Boolean,
    val model: String,
    val modelName: String,
    val effort: String,
    val context: Usage,
    val pid: Int,          // it is running now
    val resume: Boolean,
    val fork: Boolean,
    val why: String,       // why it can't be reopened
)

data class History(val items: List<Past>, val total: Int, val counts: Map<String, Int>, val hidden: Int, val more: Boolean)

/** Something the server does in the background: compacting a session into a new one. */
data class Job(
    val id: String,
    val status: String,    // running | done | failed
    val stage: String,
    val provider: String,
    val into: String,
    val title: String,
    val before: Long,
    val name: String,      // the new tmux session
    val error: String,
    val started: Double,
)

/** One agent CLI process on a server, as `/api/sessions` describes it. */
data class Session(
    val pid: Int,
    val provider: String,
    val cwd: String,
    val age: Long = 0,
    val terminal: String = "",
    val sandboxed: Boolean = false,
    val where: String = "",
    val mode: String = "interactive",
    val cpu: Double = 0.0,
    val rss: Long = 0,
    val active: Boolean = false,
    val tmux: String = "",
    val managed: Boolean = false,
    val prompt: String = "",
    val subagents: Int = 0,
    /** Claude Code's own status: busy, idle, or something that means it waits for you. Empty for the other CLIs. */
    val status: String = "",
    val title: String = "",
    val session: String = "",
    val model: String = "",
    val modelName: String = "",
    val effort: String = "",
    val context: Usage = Usage(),
    val canSwitch: Boolean = false,
    val canCompact: Boolean = false,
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
    val agents: List<Agent>,
    val sessions: List<Session>,
    val jobs: List<Job>,
    val unseen: Int,
    val newest: InboxItem?,
) {
    val operator get() = role == "operator"
    val installed get() = agents.filter { it.installed }
    fun agent(id: String) = agents.firstOrNull { it.id == id } ?: knownAgent(id)
}

data class Message(
    val role: String,      // user | agent | tool | note | screen (what a custom agent's terminal showed)
    val text: String,
    val at: Double,
    val queued: Boolean = false,
    val subagent: String = "",
    val kind: String = "", // notes: compact | limit | error
    val summary: String = "",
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
    val key: String = "",
    val pid: Int = 0,
    val cwd: String = "",
    val model: String = "",
    val modelName: String = "",
    val effort: String = "",
    val context: Usage = Usage(),
    val total: Int = 0,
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

private fun JSONArray?.strings(): List<String> = if (this == null) emptyList() else (0 until length()).map { optString(it) }

object Parse {
    private fun usage(o: JSONObject?) = if (o == null) Usage() else Usage(o.optLong("used"), o.optLong("window"), o.optInt("percent"))

    fun agent(o: JSONObject) = Agent(
        id = o.str("id"), name = o.str("name"), short = o.str("short").ifEmpty { o.str("name") }, vendor = o.str("vendor"),
        color = o.str("color"), custom = o.optBoolean("custom"), installed = o.optBoolean("installed"),
        resume = o.optBoolean("resume"), fork = o.optBoolean("fork"), switch = o.optBoolean("switch"),
        compact = o.optBoolean("compact"), compactNotes = o.optBoolean("compact_notes"), summarise = o.optBoolean("summarise"),
    )

    private fun model(o: JSONObject) = ModelInfo(o.str("id"), o.str("name").ifEmpty { o.str("id") }, o.str("note"),
        o.optJSONArray("efforts").strings(), o.str("default_effort"), o.optLong("window"))

    fun spec(o: JSONObject) = Spec(o.keys().asSequence().associateWith { key ->
        o.optJSONArray(key)?.strings()?.joinToString(", ") ?: o.str(key)
    })

    fun catalog(o: JSONObject): Catalog {
        val list = o.optJSONArray("agents").objects()
        return Catalog(
            agents = list.map(::agent),
            offers = list.associate {
                val usual = it.optJSONObject("default")
                it.str("id") to Offer(it.optJSONArray("models").objects().map(::model), it.optJSONArray("efforts").strings(),
                    usual?.str("model").orEmpty(), usual?.str("effort").orEmpty(), it.optBoolean("asking"), it.optJSONObject("spec")?.let(::spec))
            },
            presets = o.optJSONArray("presets").objects().map(::spec),
            canAdd = o.optBoolean("can_add"),
            folders = o.optJSONArray("folders").strings(),
        )
    }

    private fun past(o: JSONObject) = Past(
        key = o.str("key"), provider = o.str("provider"), session = o.str("session"), cwd = o.str("cwd"), title = o.str("title"),
        prompt = o.str("prompt"), updated = o.optDouble("updated", 0.0), oneShot = o.optBoolean("one_shot"), model = o.str("model"),
        modelName = o.str("model_name"), effort = o.str("effort"), context = usage(o.optJSONObject("context")), pid = o.optInt("pid"),
        resume = o.optBoolean("resume"), fork = o.optBoolean("fork"), why = o.str("why"),
    )

    fun history(o: JSONObject): History {
        val counts = o.optJSONObject("counts")
        return History(o.optJSONArray("items").objects().map(::past), o.optInt("total"),
            counts?.keys()?.asSequence()?.associateWith { counts.optInt(it) }.orEmpty(), o.optInt("hidden"), o.optBoolean("more"))
    }

    fun job(o: JSONObject) = Job(o.str("id"), o.str("status"), o.str("stage"), o.str("provider"), o.str("into"), o.str("title"),
        o.optLong("before"), o.str("name"), o.str("error"), o.optDouble("started", 0.0))

    fun jobs(o: JSONObject) = o.optJSONArray("jobs").objects().map(::job)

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
        title = o.str("title"),
        session = o.str("session"),
        model = o.str("model"),
        modelName = o.str("model_name"),
        effort = o.str("effort"),
        context = usage(o.optJSONObject("context")),
        canSwitch = o.optBoolean("can_switch"),
        canCompact = o.optBoolean("can_compact"),
    )

    fun item(o: JSONObject) = InboxItem(
        id = o.str("id"), kind = o.str("kind"), name = o.str("name"), size = o.optLong("size"),
        mime = o.str("mime"), note = o.str("note"), source = o.str("source"), sender = o.str("sender"),
        created = o.optDouble("created", 0.0), seen = o.optBoolean("seen"), url = o.str("url"),
    )

    fun dashboard(o: JSONObject): Dashboard {
        val inbox = o.optJSONObject("inbox")
        val tools = o.optJSONArray("tools").strings()
        return Dashboard(
            host = o.str("host"), account = o.str("account"), role = o.str("role"), home = o.str("home"),
            version = o.str("version"),
            // Servers before 0.6.0 send only the names of the CLIs they found.
            agents = o.optJSONArray("agents")?.objects()?.map(::agent)
                ?: AGENTS.filter { it.id in BEFORE_0_6 }.map { it.copy(installed = it.id in tools, fork = it.id in FORKED_BEFORE_0_6) },
            sessions = o.optJSONArray("sessions").objects().map(::session),
            jobs = jobs(o),
            unseen = inbox?.optInt("unseen") ?: 0,
            newest = inbox?.optJSONObject("newest")?.let(::item),
        )
    }

    fun conversation(o: JSONObject) = Conversation(
        provider = o.str("provider"), name = o.str("name"), session = o.str("session"), status = o.str("status"),
        title = o.str("title"),
        messages = o.optJSONArray("messages").objects().map {
            Message(it.str("role"), it.str("text"), it.optDouble("at", 0.0), it.optBoolean("queued"),
                it.str("subagent"), it.str("kind"), it.str("summary"))
        },
        subagents = o.optJSONArray("subagents").objects().map {
            Subagent(it.str("id"), it.str("description"), it.str("type"), it.str("model"), it.str("status"),
                it.optBoolean("background"), it.str("prompt"), it.optDouble("at", 0.0), it.optDouble("last", 0.0))
        },
        limit = o.str("limit"), partial = o.optBoolean("partial"), canFork = o.optBoolean("can_fork"),
        key = o.str("key"), pid = o.optInt("pid"), cwd = o.str("cwd"), model = o.str("model"), modelName = o.str("model_name"),
        effort = o.str("effort"), context = usage(o.optJSONObject("context")), total = o.optInt("total"),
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
