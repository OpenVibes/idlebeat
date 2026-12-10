package dev.openvibes.idlebeat

import java.net.URI
import java.net.URLDecoder
import kotlin.math.roundToLong

/** Plain logic with no Android types, so unit tests cover it. */

data class Agent(val name: String, val short: String, val blurb: String)

val AGENTS = linkedMapOf(
    "claude" to Agent("Claude Code", "Claude", "Anthropic"),
    "codex" to Agent("Codex", "Codex", "OpenAI"),
    "gemini" to Agent("Gemini CLI", "Gemini", "Google"),
    "agy" to Agent("Antigravity", "agy", "Google, agy"),
)

fun agentName(provider: String) = AGENTS[provider]?.name ?: provider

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

fun matches(s: Session, query: String, home: String): Boolean {
    val q = query.trim().lowercase()
    if (q.isEmpty()) return true
    return listOf(tilde(s.cwd, home), s.pid.toString(), s.tmux, s.where, agentName(s.provider), s.prompt)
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
        "limit" -> Alert("$who hit its usage limit", "$where: ${text.ifEmpty { "Continue it in another CLI from Idlebeat." }}", CH_LIMIT, false)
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
