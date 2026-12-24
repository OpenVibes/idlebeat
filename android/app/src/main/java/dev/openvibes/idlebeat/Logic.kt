package dev.openvibes.idlebeat

import java.net.URI
import java.net.URLDecoder
import kotlin.math.roundToLong

/** Plain logic with no Android types, so unit tests cover it. */

/** The CLIs Idlebeat knows, for when a server hasn't described its own (notifications, older servers). */
val AGENTS = listOf(
    Agent("claude", "Claude Code", "Claude", "Anthropic", "#f08a5d"),
    Agent("codex", "Codex", "Codex", "OpenAI", "#5fd4c4"),
    Agent("gemini", "Gemini CLI", "Gemini", "Google", "#7aa8ff"),
    Agent("agy", "Antigravity", "agy", "Google", "#b99cff"),
    Agent("opencode", "OpenCode", "OpenCode", "Any provider", "#f28fb8"),
)
val BEFORE_0_6 = setOf("claude", "codex", "gemini", "agy")
val FORKED_BEFORE_0_6 = setOf("claude", "codex")

fun knownAgent(id: String) = AGENTS.firstOrNull { it.id == id } ?: Agent(id, id.replaceFirstChar { it.uppercase() }, installed = false)
/** "#f08a5d" → its number, or null. */
fun rgb(color: String): Long? = color.removePrefix("#").takeIf { it.length == 6 }?.toLongOrNull(16)

fun agentName(id: String) = knownAgent(id).name

// ------------------------------------------------------------------ models and effort levels

/** A model and an effort level to use: null = leave as it is, "" = the agent's own default. */
data class Choice(val model: String? = null, val effort: String? = null)

/** What a session uses now, so that "leave it as it is" can be a choice. */
data class Now(val model: String, val name: String, val effort: String)

/** The model a choice comes down to, when the server told us about it. */
fun chosenModel(offer: Offer, model: String?, now: Now?): ModelInfo? {
    val id = (if (model == null) now?.model.orEmpty() else model.ifEmpty { offer.model })
    return offer.models.firstOrNull { it.id == id }
}

/** The effort levels to offer. A model typed by hand, or a default nobody knows, gets the levels every model of the agent has. */
fun effortsFor(offer: Offer, model: String?, now: Now?): List<String> = chosenModel(offer, model, now)?.efforts ?: offer.efforts

/** The effort level the agent itself would use with this model, "" if unknown. */
fun usualEffort(offer: Offer, model: String?, now: Now?): String {
    val info = chosenModel(offer, model, now) ?: return ""
    return (if (info.id == offer.model) offer.effort else "").ifEmpty { info.defaultEffort }
}

/** What to send: only what should change. An effort the model doesn't have goes back to the default. */
fun settled(offer: Offer, model: String?, effort: String?, now: Now?): Choice {
    val offered = effortsFor(offer, model, now)
    return Choice(
        model = model,
        effort = when {
            offered.isEmpty() -> if (now != null && model == null) null else ""
            effort == null -> if (now != null) null else ""
            effort.isNotEmpty() && effort !in offered -> ""
            else -> effort
        },
    )
}

/** Models under the provider they come from ("opencode/big-pickle"); "" for the ones without. */
fun modelGroups(models: List<ModelInfo>, query: String): List<Pair<String, List<ModelInfo>>> {
    val q = query.trim().lowercase()
    return models.filter { q.isEmpty() || "${it.name} ${it.id} ${it.note}".lowercase().contains(q) }
        .groupBy { if ('/' in it.id) it.id.substringBefore('/') else "" }.toList()
}

fun modelWords(name: String, effort: String) = listOf(name, effort).filter { it.isNotEmpty() }.joinToString(" · ")

// ------------------------------------------------------------------ one session, running or earlier

/** Everything the app knows about a session, whichever kind it is. */
data class Subject(
    val ref: Ref,
    val provider: String,
    val cwd: String,
    val title: String,
    val model: String,
    val modelName: String,
    val effort: String,
    val context: Usage,
    val session: Session?,   // while it runs
    val past: Past?,         // from the history
    val known: Boolean,      // the CLI's own conversation was found
    val limit: Boolean,      // it ran out of usage
) {
    val now get() = if (model.isEmpty() && effort.isEmpty()) null else Now(model, modelName, effort)
    val why get() = past?.why.orEmpty()
}

fun subjectOf(ref: Ref, session: Session?, past: Past?, convo: Conversation?): Subject? {
    val limit = convo?.limit?.isNotEmpty() == true
    if (session != null) return Subject(ref, session.provider, session.cwd, session.title.ifEmpty { convo?.title.orEmpty() },
        session.model, session.modelName, session.effort, session.context, session, null,
        session.session.isNotEmpty() || convo?.session?.isNotEmpty() == true, limit)
    val c = convo?.takeIf { it.provider.isNotEmpty() }
    if (c == null && past == null) return null
    return Subject(ref, past?.provider ?: c!!.provider, past?.cwd ?: c!!.cwd, past?.title?.ifEmpty { past.prompt } ?: c!!.title,
        c?.model ?: past!!.model, c?.modelName ?: past!!.modelName, c?.effort ?: past!!.effort, c?.context ?: past!!.context,
        null, past, true, limit)
}

/** A running session that has just ended, as the history will show it. */
fun pastOf(c: Conversation, agent: Agent, now: Double) = Past(c.key, c.provider, c.session, c.cwd, c.title, "", now, false,
    c.model, c.modelName, c.effort, c.context, 0, agent.resume, agent.fork, "")

/** How a session can carry on: reopened, as a copy, or read by a new session. */
enum class Way { RESUME, FORK, HANDOFF }

fun waysTo(agent: Agent, s: Subject): List<Way> = buildList {
    val same = agent.id == s.provider
    if (same && s.session == null && (s.past?.resume ?: agent.resume)) add(Way.RESUME)
    if (same && agent.fork && s.known && s.why.isEmpty()) add(Way.FORK)
    add(Way.HANDOFF)
}

// ------------------------------------------------------------------ server addresses

const val DEFAULT_PORT = 8840

/**
 * A server address as typed ("100.101.102.103", "100.101.102.103:9000", "http://…/") → "http://host:port/".
 * Only Tailscale's 100.64.0.0/10 range is accepted unless [anyHost] (debug builds, for the demo server).
 */
fun serverUrl(input: String, anyHost: Boolean = false): String? {
    var text = input.trim()
    if (text.isEmpty()) return null
    if (!text.contains("://")) text = "http://$text"
    val uri = try { URI(text) } catch (e: Exception) { return null }
    if (uri.scheme != "http" && uri.scheme != "https") return null
    if (uri.rawUserInfo != null || (uri.rawPath ?: "").trim('/').isNotEmpty() || uri.rawQuery != null || uri.rawFragment != null) return null
    val host = uri.host ?: return null
    if (!anyHost && !isTailnet(host)) return null
    val port = if (uri.port == -1) DEFAULT_PORT else uri.port
    if (port !in 1..65535) return null
    return "${uri.scheme}://$host:$port/"
}

fun isTailnet(host: String): Boolean {
    val parts = host.split(".")
    if (parts.size != 4) return false
    val n = parts.map { it.toIntOrNull() ?: return false }
    if (n.any { it !in 0..255 }) return false
    return n[0] == 100 && n[1] in 64..127
}

data class Pairing(val server: String, val name: String, val key: String)

/** idlebeat://add?server=http://100.x.y.z:8840/&name=box&key=… (printed by `manager.py account … --link`). */
fun pairing(link: String, anyHost: Boolean = false): Pairing? {
    val uri = try { URI(link) } catch (e: Exception) { return null }
    if (uri.scheme != "idlebeat" || uri.host != "add") return null
    val q = (uri.rawQuery ?: "").split("&").filter { "=" in it }.associate {
        val (k, v) = it.split("=", limit = 2)
        URLDecoder.decode(k, "UTF-8") to URLDecoder.decode(v, "UTF-8")
    }
    val server = serverUrl(q["server"] ?: "", anyHost) ?: return null
    val key = q["key"]?.trim().orEmpty()
    if (key.length < 8 || key.any { it.isWhitespace() }) return null
    return Pairing(server, q["name"]?.take(60).orEmpty(), key)
}

fun tilde(path: String, home: String): String =
    if (home.isNotEmpty() && (path == home || path.startsWith("$home/"))) "~" + path.removePrefix(home) else path

fun folderName(path: String) = path.trimEnd('/').substringAfterLast('/').ifEmpty { path }

fun duration(seconds: Long): String {
    val s = seconds.coerceAtLeast(0)
    return when {
        s < 60 -> "${s}s"
        s < 3600 -> "${s / 60}m"
        s < 86400 -> "${s / 3600}h %02dm".format((s % 3600) / 60)
        else -> "${s / 86400}d ${(s % 86400) / 3600}h"
    }
}

/** Decimal units, like the dashboard: 1 MB = 1000 KB. */
fun bytes(n: Long): String {
    if (n < 1000) return "$n B"
    var v = n.toDouble()
    for (unit in listOf("KB", "MB", "GB", "TB")) {
        v /= 1000
        if (v < 1000 || unit == "TB") return if (v < 100) "%.1f %s".format(v, unit) else "${v.roundToLong()} $unit"
    }
    return "$n B"
}

/** 1500 → "1.5k", 258400 → "258k", 1000000 → "1M". */
fun tokens(n: Long): String {
    if (n < 1000) return n.toString()
    val k = n < 1_000_000
    val v = n / (if (k) 1e3 else 1e6)
    return (if (v < 10) "%.1f".format(java.util.Locale.ROOT, v).removeSuffix(".0") else v.roundToLong().toString()) + if (k) "k" else "M"
}

fun contextWords(u: Usage) = when {
    u.used <= 0 -> ""
    u.window > 0 -> "${tokens(u.used)} of ${tokens(u.window)} tokens"
    else -> "${tokens(u.used)} tokens"
}

/** The heading an earlier session sits under: Today, Yesterday, a weekday, then months. */
fun dayOf(epochSeconds: Double, today: java.time.LocalDate, zone: java.time.ZoneId): String {
    val day = java.time.Instant.ofEpochSecond(epochSeconds.toLong()).atZone(zone).toLocalDate()
    val days = java.time.temporal.ChronoUnit.DAYS.between(day, today)
    return when {
        days <= 0 -> "Today"
        days == 1L -> "Yesterday"
        days < 7 -> day.format(java.time.format.DateTimeFormatter.ofPattern("EEEE"))
        else -> day.format(java.time.format.DateTimeFormatter.ofPattern("MMMM yyyy"))
    }
}

fun plural(n: Int, one: String, many: String) = "$n ${if (n == 1) one else many}"

fun ago(epochSeconds: Double, nowSeconds: Double): String {
    if (epochSeconds <= 0) return ""
    val d = (nowSeconds - epochSeconds).toLong()
    return when {
        d < 45 -> "just now"
        d < 3600 -> "${(d + 30) / 60}m ago"
        d < 86400 -> "${d / 3600}h ago"
        else -> "${d / 86400}d ago"
    }
}

enum class State { WORKING, WAITING, IDLE }

/**
 * Working or idle, without flicker: CPU over 5% counts as working and is held for [hold] ms after the last busy
 * sample (the dashboard does the same). Claude Code reports its own status, which wins.
 */
class Pulse(private val hold: Long = 20_000) {
    private val lastBusy = HashMap<Int, Long>()

    fun state(s: Session, now: Long): State {
        when (s.status) {
            "busy" -> { lastBusy[s.pid] = now; return State.WORKING }
            "idle" -> { lastBusy.remove(s.pid); return State.IDLE }
            "" -> {}
            else -> return State.WAITING
        }
        if (s.active) lastBusy[s.pid] = now
        val last = lastBusy[s.pid] ?: return State.IDLE
        return if (now - last < hold) State.WORKING else State.IDLE
    }

    fun forget(alive: Set<Int>) { lastBusy.keys.retainAll(alive) }
}

data class Group(val folder: String, val sessions: List<Session>)

/** Sessions under the folder they work in, the folder with the newest session first. */
fun groupByFolder(sessions: List<Session>): List<Group> =
    sessions.groupBy { it.cwd }
        .map { (folder, list) -> Group(folder, list.sortedBy { it.age }) }
        .sortedBy { g -> g.sessions.minOf { it.age } }

fun matches(s: Session, query: String, home: String, agent: String = agentName(s.provider)): Boolean {
    val q = query.trim().lowercase()
    if (q.isEmpty()) return true
    return listOf(tilde(s.cwd, home), s.pid.toString(), s.tmux, s.where, agent, s.prompt, s.title, s.modelName)
        .any { it.lowercase().contains(q) }
}

/** "tmux · claude-7c21e0", "VS Code", "SSH · one-shot" and a quieter second line. */
fun whereLines(s: Session): Pair<String, String> {
    val first = when {
        s.tmux.isNotEmpty() -> "tmux · ${s.tmux}"
        s.where.isNotEmpty() -> s.where
        else -> "Background"
    }
    val kind = when (s.mode) {
        "headless" -> "One-shot"
        "ide" -> "Editor session"
        "interactive" -> "Interactive"
        else -> s.mode.replaceFirstChar { it.uppercase() }
    }
    val tty = s.terminal.removePrefix("/dev/")
    return first to listOf(kind, tty, "PID ${s.pid}").filter { it.isNotEmpty() }.joinToString(" · ")
}

// ------------------------------------------------------------------ chat

sealed class ChatItem {
    data class Text(val message: Message) : ChatItem()
    data class Steps(val steps: List<Message>) : ChatItem()
}

/** Tool calls between two replies fold into one "N steps" row. */
fun chatItems(messages: List<Message>): List<ChatItem> {
    val out = ArrayList<ChatItem>()
    val steps = ArrayList<Message>()
    fun flush() { if (steps.isNotEmpty()) { out += ChatItem.Steps(steps.toList()); steps.clear() } }
    for (m in messages) {
        if (m.role == "tool") steps += m else { flush(); out += ChatItem.Text(m) }
    }
    flush()
    return out
}

/** A small Markdown subset, enough for agent replies: headings, bullets, numbered lists, code blocks, quotes. */
sealed class Block {
    data class Para(val text: String) : Block()
    data class Heading(val text: String) : Block()
    data class Bullet(val text: String, val mark: String) : Block()
    data class Code(val text: String) : Block()
    data class Quote(val text: String) : Block()
}

fun blocks(text: String): List<Block> {
    val out = ArrayList<Block>()
    val para = StringBuilder()
    fun flush() { if (para.isNotBlank()) out += Block.Para(para.toString().trim()); para.clear() }
    val lines = text.replace("\r\n", "\n").split("\n")
    var i = 0
    while (i < lines.size) {
        val line = lines[i]
        val t = line.trimStart()
        when {
            t.startsWith("```") -> {
                flush()
                val code = ArrayList<String>()
                i++
                while (i < lines.size && !lines[i].trimStart().startsWith("```")) { code += lines[i]; i++ }
                out += Block.Code(code.joinToString("\n"))
            }
            t.startsWith("#") && t.trimStart('#').startsWith(" ") -> { flush(); out += Block.Heading(t.trimStart('#').trim()) }
            t.startsWith("- ") || t.startsWith("* ") || t.startsWith("• ") -> { flush(); out += Block.Bullet(t.drop(2).trim(), "•") }
            Regex("""^(\d{1,3})[.)] """).find(t) != null -> {
                flush()
                val m = Regex("""^(\d{1,3})[.)] """).find(t)!!
                out += Block.Bullet(t.substring(m.range.last + 1).trim(), m.groupValues[1] + ".")
            }
            t.startsWith("> ") -> { flush(); out += Block.Quote(t.drop(2)) }
            t.isEmpty() -> flush()
            else -> { if (para.isNotEmpty()) para.append('\n'); para.append(line) }
        }
        i++
    }
    flush()
    return out
}

enum class Span { PLAIN, BOLD, CODE, ITALIC }

/** Inline `code`, **bold** and *italic*. Unclosed marks stay as typed. */
fun spans(text: String): List<Pair<Span, String>> {
    val out = ArrayList<Pair<Span, String>>()
    val plain = StringBuilder()
    fun push(kind: Span, s: String) {
        if (kind == Span.PLAIN) { plain.append(s); return }
        if (plain.isNotEmpty()) { out += Span.PLAIN to plain.toString(); plain.clear() }
        out += kind to s
    }
    var i = 0
    while (i < text.length) {
        val rest = text.substring(i)
        val (kind, mark) = when {
            rest.startsWith("`") -> Span.CODE to "`"
            rest.startsWith("**") -> Span.BOLD to "**"
            rest.startsWith("*") && rest.length > 1 && !rest[1].isWhitespace() -> Span.ITALIC to "*"
            else -> null to ""
        }
        if (kind != null) {
            val end = text.indexOf(mark, i + mark.length)
            if (end > i + mark.length) {
                push(kind, text.substring(i + mark.length, end))
                i = end + mark.length
                continue
            }
        }
        push(Span.PLAIN, text[i].toString())
        i++
    }
    if (plain.isNotEmpty()) out += Span.PLAIN to plain.toString()
    return out
}

/** Text without Markdown marks, for notifications. */
fun plainText(text: String): String =
    blocks(text).joinToString("\n") { b ->
        val inner = when (b) {
            is Block.Para -> b.text
            is Block.Heading -> b.text
            is Block.Bullet -> "${b.mark} ${b.text}"
            is Block.Code -> b.text
            is Block.Quote -> b.text
        }
        spans(inner).joinToString("") { it.second }
    }.trim()

// ------------------------------------------------------------------ notifications

data class Alert(val title: String, val body: String, val channel: String, val canReply: Boolean)

const val CH_FINISHED = "finished"
const val CH_WAITING = "waiting"
const val CH_LIMIT = "limit"
const val CH_FILES = "files"
const val CH_DOWN = "down"
const val CH_SESSIONS = "sessions"
const val CH_WATCH = "watch"

/** What a feed event says in a notification, or null for events nobody asked to hear about. */
fun alertFor(e: Event, server: String, home: String = ""): Alert? {
    val who = agentName(e.provider)
    val where = folderName(e.cwd)
    val text = plainText(e.text).take(400)
    return when (e.kind) {
        "finished" -> Alert("$who finished in $where", text.ifEmpty { "Waiting for your next message on $server." }, CH_FINISHED, e.tmux.isNotEmpty())
        "waiting" -> Alert("$who needs you in $where", text.ifEmpty { "It's waiting for an answer on $server." }, CH_WAITING, e.tmux.isNotEmpty())
        "limit" -> Alert("$who hit its usage limit", "$where: ${text.ifEmpty { "Continue it in another agent from Idlebeat." }}", CH_LIMIT, false)
        "down" -> Alert("${e.title.ifEmpty { who }} went down", text.ifEmpty { "It stopped before its work was done." }, CH_DOWN, false)
        "file" -> Alert("File from your agents: ${e.name}", text.ifEmpty { "Saved in the Idlebeat inbox on $server." }, CH_FILES, false)
        "note" -> Alert("Note from your agents", text, CH_FILES, false)
        "started" -> Alert("$who started in $where", tilde(e.cwd, home), CH_SESSIONS, false)
        "ended" -> Alert("$who ended in $where", "The session on $server exited.", CH_SESSIONS, false)
        else -> null
    }
}

/** First message of a new session: the folder must be inside the server user's home ("~/…" or absolute). */
fun cleanFolder(input: String): String {
    val t = input.trim()
    return if (t.isEmpty()) "~/Desktop" else t
}
