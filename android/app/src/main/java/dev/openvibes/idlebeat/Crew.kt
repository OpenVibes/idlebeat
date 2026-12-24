package dev.openvibes.idlebeat

import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.max
import kotlin.math.roundToInt

/** The hierarchy: who started whom, on every computer that reports to a server. No Android types, so unit tests cover it. */

data class LimitWindow(val title: String, val left: Double, val resetsAt: Double)

/** How much of an agent's usage limit is left. [left] is the window that runs out first; [old] when nobody has looked for a while. */
data class Limit(val left: Double, val window: String, val resetsAt: Double, val old: Boolean, val juice: Boolean, val at: Double, val windows: List<LimitWindow>,
    val told: Boolean = false)   // the agent said so itself

/** One agent CLI's limit on one computer. */
data class Pot(val agent: String, val account: String, val plan: String, val limit: Limit?)

data class Computer(val id: String, val name: String, val os: String, val online: Boolean, val seen: Double, val pots: List<Pot>)

/** An agent in the tree: a session, or a subagent inside one. */
data class Node(
    val id: String,
    val boss: String = "",
    val agent: String = "",
    val name: String = "",
    val role: String = "",
    val task: String = "",
    val note: String = "",
    val model: String = "",
    val effort: String = "",
    val state: String = "idle",   // working waiting idle starting done ended failed down offline
    val where: String = "",
    val tmux: String = "",
    val cwd: String = "",
    val pid: Int = 0,
    val subagent: String = "",    // its id inside the session, for subagents
    val inside: Boolean = false,  // a subagent
    val started: Double = 0.0,
    val ended: Double = 0.0,
    val computer: String = "",
    val local: Boolean = false,   // runs on the server itself, so its conversation can be opened
    val accountId: String = "",
    val account: String = "",
    val plan: String = "",
    val limit: Limit? = null,
    val kept: Boolean = false,    // nobody sees it running: it is here by its own or its manager's word
    val heard: Double = 0.0,      // when that last came
) {
    val over get() = state in OVER
    /** Out of its limit: it won't get further until the limit resets. */
    val dry get() = limit != null && !limit.old && limit.left <= 0.5 && !over && state != "working"
}

private val OVER = setOf("done", "ended", "failed", "down")

data class Crew(val computers: List<Computer>, val nodes: List<Node>, val juice: Boolean, val juiceUrl: String, val juiceError: String) {
    private val under = nodes.groupBy { it.boss }
    fun children(id: String) = under[id].orEmpty()
    fun node(id: String) = nodes.firstOrNull { it.id == id }
    fun computer(id: String) = computers.firstOrNull { it.id == id }
    fun below(id: String): List<Node> = children(id).flatMap { listOf(it) + below(it.id) }
}

/** One line of the tree as it is drawn: how deep, and which of the lines to its left go on below it. */
data class Twig(val node: Node, val depth: Int, val rails: List<Boolean>, val last: Boolean, val open: Boolean)

/** The tree from top to bottom, teams first and then those who work alone. [folded]: agents whose team is hidden. */
fun twigs(crew: Crew, folded: Set<String> = emptySet()): List<Twig> {
    val out = ArrayList<Twig>()
    fun add(n: Node, depth: Int, rails: List<Boolean>, last: Boolean) {
        val kids = crew.children(n.id)
        val open = kids.isNotEmpty() && n.id !in folded
        out += Twig(n, depth, rails, last, open)
        if (open) kids.forEachIndexed { i, k -> add(k, depth + 1, if (depth == 0) emptyList() else rails + !last, i == kids.lastIndex) }
    }
    val tops = crew.children("")
    (tops.filter { crew.children(it.id).isNotEmpty() } + tops.filter { crew.children(it.id).isEmpty() }).forEach { add(it, 0, emptyList(), true) }
    return out
}

/** Where an agent sits in the chart, counted in slots from the left. [boss] is its boss's place in the list, -1 at the top. [more]: helpers folded into this one. */
data class Seat(val node: Node, val x: Float, val depth: Int, val boss: Int, val more: Int = 0)

private const val HELPERS = 8   // finished helpers of one agent that are shown before the rest is folded away

/** A team as a chart: every agent gets a slot, and a boss sits above the middle of the team. The boss comes before its team in the list. */
fun seats(crew: Crew, top: Node, folded: Set<String> = emptySet(), unfolded: Set<String> = emptySet()): List<Seat> {
    val out = ArrayList<Seat>()
    fun sit(n: Node, left: Float, depth: Int, boss: Int): Float {   // gives back how many slots it took
        val me = out.size
        out += Seat(n, left, depth, boss)
        val kids = crew.children(n.id)
        val over = kids.filter { it.over && crew.children(it.id).isEmpty() }
        val hidden = when {
            n.id in folded -> kids
            over.size > HELPERS && n.id !in unfolded -> over.dropLast(2)
            else -> emptyList()
        }
        var at = left
        val centres = ArrayList<Float>()
        for (k in kids - hidden.toSet()) {
            val seat = out.size
            at += sit(k, at, depth + 1, me)
            centres += out[seat].x
        }
        if (hidden.isNotEmpty()) {
            centres += at + .5f
            out += Seat(n, at + .5f, depth + 1, me, if (n.id in folded) crew.below(n.id).size else hidden.size)
            at += 1
        }
        out[me] = out[me].copy(x = if (centres.isEmpty()) left + .5f else (centres.first() + centres.last()) / 2)
        return max(1f, at - left)
    }
    sit(top, 0f, 0, -1)
    return out
}

/** How many slots wide a chart is. */
fun width(seats: List<Seat>) = seats.maxOf { it.x } + .5f

private val CLI_MARK = mapOf("claude" to "claude", "codex" to "openai", "gemini" to "gemini", "agy" to "gemini", "opencode" to "opencode")

/** Whose model an agent runs: by the model's name, else by the CLI. */
fun markOf(n: Node): Mark? = MARKS.values.firstOrNull { n.model.isNotEmpty() && it.models.containsMatchIn(n.model) } ?: MARKS[CLI_MARK[n.agent]]

fun title(n: Node) = n.name.ifEmpty { n.task }.ifEmpty { agentName(n.agent) }

/** Subagents live inside a session, so they don't make it a manager. */
fun roleOf(n: Node, crew: Crew): String = when {
    n.role.isNotEmpty() -> n.role
    n.inside -> "Subagent"
    crew.children(n.id).any { !it.inside } -> if (n.boss.isEmpty()) "Manager" else "Lead"
    n.boss.isNotEmpty() -> "Worker"
    else -> ""
}

fun stateWords(n: Node) = if (n.dry) "Out of limit" else when (n.state) {
    "working" -> "Working"
    "waiting" -> "Needs you"
    "starting" -> "Starting"
    "done" -> "Done"
    "ended" -> "Ended"
    "failed" -> "Failed"
    "down" -> "Down"
    "offline" -> if (n.kept) "No word" else "Offline"
    else -> "Idle"
}

fun accountWords(n: Node) = when {
    n.account.isNotEmpty() -> listOf(n.account, n.plan).filter { it.isNotEmpty() }.joinToString(" · ")
    n.accountId.isNotEmpty() -> "Another account (${n.accountId.take(4)})"
    else -> "Account unknown"
}

fun percent(limit: Limit) = "${limit.left.roundToInt()}%"

/** "in 40 min", "in 5 h", "in 3 days". */
fun until(epochSeconds: Double, nowSeconds: Double): String {
    val minutes = max(1, ((epochSeconds - nowSeconds) / 60).roundToInt())
    return when {
        minutes < 60 -> "in $minutes min"
        minutes < 48 * 60 -> "in ${(minutes / 60.0).roundToInt()} h"
        else -> "in ${(minutes / 1440.0).roundToInt()} days"
    }
}

object CrewParse {
    private fun JSONObject.str(key: String) = if (isNull(key)) "" else optString(key, "")
    private fun JSONObject.num(key: String) = optDouble(key, 0.0).let { if (it.isNaN()) 0.0 else it }
    private fun JSONArray?.objects(): List<JSONObject> = if (this == null) emptyList() else (0 until length()).mapNotNull { optJSONObject(it) }

    private fun limit(o: JSONObject?): Limit? {
        val windows = o?.optJSONArray("windows").objects().map { LimitWindow(it.str("title"), it.num("left"), it.num("resets_at")) }
        if (o == null || windows.isEmpty()) return null
        return Limit(o.num("left"), o.str("window"), o.num("resets_at"), o.optBoolean("old"), o.str("source") == "juice", o.num("at"), windows, o.str("source") == "agent")
    }

    private fun node(o: JSONObject): Node {
        val account = o.optJSONObject("account")
        return Node(
            id = o.str("id"), boss = o.str("boss"), agent = o.str("agent"), name = o.str("name"), role = o.str("role"), task = o.str("task"), note = o.str("note"),
            model = o.str("model"), effort = o.str("effort"), state = o.str("state"), where = o.str("where"), tmux = o.str("tmux"), cwd = o.str("cwd"),
            pid = o.optInt("pid"), subagent = o.str("sub"), inside = o.str("kind") == "subagent", started = o.num("started"), ended = o.num("ended"),
            computer = o.str("device"), local = o.optBoolean("local"), accountId = account?.str("id").orEmpty(), account = account?.str("label").orEmpty(),
            plan = account?.str("plan").orEmpty(), limit = limit(o.optJSONObject("limit")), kept = o.optBoolean("kept"), heard = o.num("heard"),
        )
    }

    fun crew(o: JSONObject): Crew {
        val juice = o.optJSONObject("juice")
        return Crew(
            computers = o.optJSONArray("devices").objects().map { d ->
                Computer(d.str("id"), d.str("name"), d.str("os"), d.optBoolean("online"), d.num("seen"),
                    d.optJSONArray("glasses").objects().map { Pot(it.str("agent"), it.str("account"), it.str("plan"), limit(it)) })
            },
            nodes = o.optJSONArray("nodes").objects().map(::node),
            juice = juice?.optBoolean("connected") == true, juiceUrl = juice?.str("url").orEmpty(), juiceError = juice?.str("error").orEmpty(),
        )
    }
}
