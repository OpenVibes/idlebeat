package dev.openvibes.idlebeat

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

sealed class Screen {
    data object Servers : Screen()
    data class Board(val server: String) : Screen()
    /** One session, running or earlier. */
    data class Chat(val server: String, val ref: Ref, val tab: Int = 0) : Screen()
    data class Sub(val server: String, val ref: Ref, val id: String, val title: String) : Screen()
    data class Agents(val server: String) : Screen()
    data class Inbox(val server: String) : Screen()
    data object Settings : Screen()
}

/** Sheets and dialogs that float over a screen. */
sealed class Sheet {
    data class AddServer(val pairing: Pairing? = null, val edit: Server? = null) : Sheet()
    data class NewSession(val server: String, val agent: String = "") : Sheet()
    /** [other] suggests another agent than the session's own; [note] says why this opened instead of something else. */
    data class CarryOn(val server: String, val ref: Ref, val other: Boolean = false, val note: String = "") : Sheet()
    data class SwitchModel(val server: String, val pid: Int) : Sheet()
    data class Compact(val server: String, val ref: Ref) : Sheet()
    /** One agent of the hierarchy. */
    data class Member(val server: String, val id: String) : Sheet()
    data class Juice(val server: String) : Sheet()
    data class EditAgent(val server: String, val spec: Spec, val editing: String = "") : Sheet()
}

/** A short message at the bottom of the screen, with one thing to do about it. */
data class Toast(val text: String, val action: String = "", val run: () -> Unit = {})

class AppModel(app: Application) : AndroidViewModel(app) {
    val store = Store(app)
    val stack = mutableStateListOf<Screen>()
    var sheet by mutableStateOf<Sheet?>(null)
    var toast by mutableStateOf<Toast?>(null)

    /** The newest dashboard of each server, and why the last refresh failed. */
    val boards = mutableStateMapOf<String, Dashboard>()
    val errors = mutableStateMapOf<String, String>()
    val pulses = HashMap<String, Pulse>()

    /** What each server's agents offer (models, effort levels), and when that was asked. */
    val catalogs = mutableStateMapOf<String, Catalog>()
    private val catalogAt = HashMap<String, Long>()
    /** Conversations that were opened, and the earlier sessions they may belong to. */
    val convos = mutableStateMapOf<Pair<String, Ref>, Conversation>()
    val pasts = mutableStateMapOf<Pair<String, Ref>, Past>()
    /** The hierarchy each server knows, why it couldn't be read, and the teams that are folded away. */
    val crews = mutableStateMapOf<String, Crew>()
    val crewErrors = mutableStateMapOf<String, String>()
    var folded by mutableStateOf(emptySet<String>())
    var unfolded by mutableStateOf(emptySet<String>())   // whose finished helpers are all shown
    /** Running sessions (0), earlier ones (1) or the hierarchy (2) on a server's board. */
    val views = mutableStateMapOf<String, Int>()
    private val histories = HashMap<String, HistoryState>()
    private val watched = HashMap<String, MutableSet<String>>()   // jobs seen running, so their end can be told
    var servers by mutableStateOf(store.servers())
        private set

    val anyHost = BuildConfig.DEBUG   // debug builds may use the demo server on 10.0.2.2

    init {
        home()
    }

    val screen get() = stack.lastOrNull() ?: Screen.Servers

    fun home() {
        stack.clear()
        val last = store.lastServer
        when {
            servers.size == 1 -> stack += Screen.Board(servers[0].id)
            servers.any { it.id == last } -> { stack += Screen.Servers; stack += Screen.Board(last) }
            else -> stack += Screen.Servers
        }
    }

    fun open(s: Screen) {
        if (s is Screen.Board) store.lastServer = s.server
        // A session opened from a notification while another is on screen replaces it rather than piling up.
        if (stack.lastOrNull()?.let { it::class == s::class } == true && s !is Screen.Board) stack[stack.lastIndex] = s
        else stack += s
    }

    fun replace(s: Screen) { if (stack.isEmpty()) stack += s else stack[stack.lastIndex] = s }

    fun back(): Boolean {
        if (sheet != null) { sheet = null; return true }
        if (stack.size <= 1) {
            // From a single server's board, back goes to the server list rather than closing the app.
            if (stack.lastOrNull() is Screen.Board && servers.size > 1) { stack.clear(); stack += Screen.Servers; return true }
            return false
        }
        stack.removeAt(stack.lastIndex)
        return true
    }

    fun say(text: String, action: String = "", run: () -> Unit = {}) {
        val mine = Toast(text, action, run)
        toast = mine
        viewModelScope.launch {
            delay(if (action.isEmpty()) 3500 else 8000)
            if (toast === mine) toast = null
        }
    }

    fun reloadServers() { servers = store.servers() }

    fun api(server: String): Api? = store.api(server)

    fun serverName(id: String) = servers.firstOrNull { it.id == id }?.name ?: "Server"

    suspend fun refresh(server: String): Dashboard? {
        val api = api(server) ?: run { errors[server] = "No key saved for this server"; return null }
        return try {
            val d = api.dashboard()
            boards[server] = d
            errors.remove(server)
            followJobs(server, api, d)
            d
        } catch (e: ApiException) {
            errors[server] = when (e.code) {
                401 -> "This key isn't valid on ${api.server.name}. Edit the server to enter a new one."
                else -> e.message ?: "Something went wrong"
            }
            null
        }
    }

    suspend fun loadCrew(server: String) {
        val api = api(server) ?: return
        try {
            crews[server] = api.crew()
            crewErrors.remove(server)
        } catch (e: ApiException) {
            if (e.code == 404) crewErrors[server] = "This server runs an older Idlebeat. Update it to see the hierarchy."
            else if (server !in errors) crewErrors[server] = e.message ?: "Something went wrong"
        }
    }

    /** Change something in the hierarchy, then show it. */
    suspend fun change(server: String, what: suspend (Api) -> Unit) {
        try { what(api(server) ?: return) } catch (e: ApiException) { say(e.message ?: "That didn't work") }
        loadCrew(server)
    }

    // ------------------------------------------------------------------ sessions

    fun session(server: String, pid: Int) = boards[server]?.sessions?.firstOrNull { it.pid == pid }

    fun agent(server: String, id: String) = boards[server]?.agent(id) ?: knownAgent(id)

    fun subject(server: String, ref: Ref) =
        subjectOf(ref, if (ref.running) session(server, ref.pid) else null, pasts[server to ref], convos[server to ref])

    fun openPast(server: String, past: Past) {
        if (past.pid != 0 && session(server, past.pid) != null) return open(Screen.Chat(server, Ref(past.pid)))
        val ref = Ref(key = past.key)
        pasts[server to ref] = past
        open(Screen.Chat(server, ref))
    }

    /** The open session has just ended: it carries on as an earlier one. False when its conversation isn't known. */
    fun ended(server: String, ref: Ref): Boolean {
        val c = convos[server to ref]?.takeIf { it.key.isNotEmpty() } ?: return false
        val now = Ref(key = c.key)
        pasts[server to now] = pastOf(c, agent(server, c.provider), System.currentTimeMillis() / 1000.0)
        convos[server to now] = c.copy(pid = 0)
        if ((screen as? Screen.Chat)?.ref == ref) replace(Screen.Chat(server, now))
        return true
    }

    fun history(server: String) = histories.getOrPut(server) { HistoryState() }

    /** The models every agent offers. Asking the CLIs takes the server a moment, so the answer is kept for a minute. */
    suspend fun loadCatalog(server: String, refresh: Boolean = false, force: Boolean = false): Catalog? {
        val kept = catalogs[server]
        if (kept != null && !refresh && !force && System.currentTimeMillis() - (catalogAt[server] ?: 0) < 60_000) return kept
        val api = api(server) ?: return kept
        return try {
            (if (refresh) api.refreshCatalog() else api.catalog()).also {
                catalogs[server] = it
                catalogAt[server] = System.currentTimeMillis()
            }
        } catch (e: ApiException) { kept }
    }

    /** After an agent was added, changed or removed. Outlives the sheet that did it. */
    fun agentsChanged(server: String) = viewModelScope.launch { loadCatalog(server, force = true); refresh(server) }

    fun watchJob(server: String, id: String) {
        if (id.isNotEmpty()) watched.getOrPut(server) { mutableSetOf() } += id
    }

    private suspend fun followJobs(server: String, api: Api, d: Dashboard) {
        val mine = watched.getOrPut(server) { mutableSetOf() }
        d.jobs.forEach { mine += it.id }
        val over = mine.filter { id -> d.jobs.none { it.id == id } }
        if (over.isEmpty()) return
        val jobs = try { api.jobs() } catch (e: ApiException) { return }
        for (id in over) {
            val j = jobs.firstOrNull { it.id == id }
            if (j?.status == "running") continue
            mine -= id
            when (j?.status) {
                "failed" -> say("Compacting failed: ${j.error}")
                "done" -> say("Compacted" + (if (j.before > 0) " from ${tokens(j.before)} tokens" else "") +
                    " into a new ${d.agent(j.into).name} session", "Open") { openWhenListed(server, j.name) }
            }
        }
        history(server).at = 0
    }

    /** For changes a server needs a moment to show. */
    fun refreshSoon(server: String) = viewModelScope.launch {
        for (wait in listOf(800L, 1500L, 3000L)) { delay(wait); refresh(server) }
    }

    fun pulse(server: String) = pulses.getOrPut(server) { Pulse() }

    /** Saves a server after checking the key works there. Returns an error message, or null when saved. */
    suspend fun addServer(name: String, address: String, key: String, editing: Server?): String? {
        val url = serverUrl(address, anyHost)
            ?: return if (anyHost) "Enter an address like 100.101.102.103 or http://10.0.2.2:8841"
            else "Enter the server's Tailscale address, like 100.101.102.103 (port 8840 unless you changed it)."
        val k = key.trim().ifEmpty { editing?.let { store.key(it.id) } ?: return "Paste the account key the server printed." }
        val probe = Api(Server("probe", name.ifBlank { "the server" }, url), k)
        val d = try { probe.dashboard() } catch (e: ApiException) {
            return if (e.code == 401) "The server didn't accept that key." else e.message
        }
        if (editing != null && editing.url != url) store.remove(editing.id)
        val id = store.put(name.ifBlank { d.host.substringBefore('.') }, url, k)
        if (editing != null && name.isNotBlank()) store.rename(id, name)
        reloadServers()
        boards[id] = d
        errors.remove(id)
        store.setCursor(id, "", 0)   // start the event feed from now
        PollWorker.schedule(getApplication())
        LiveWatchService.apply(getApplication())
        stack.clear()
        if (servers.size > 1) stack += Screen.Servers
        open(Screen.Board(id))
        return null
    }

    /** After a start, carrying on or compacting, open the new session as soon as it shows up in the list. */
    fun openWhenListed(server: String, tmux: String) = viewModelScope.launch {
        history(server).at = 0
        repeat(12) {
            val s = refresh(server)?.sessions?.firstOrNull { it.tmux == tmux }
            if (s != null) { open(Screen.Chat(server, Ref(s.pid))); return@launch }
            delay(1000)
        }
        say("Started $tmux. It will show up in the list in a moment.")
    }

    fun removeServer(id: String) {
        store.remove(id)
        boards.remove(id)
        errors.remove(id)
        reloadServers()
        LiveWatchService.apply(getApplication())
        home()
    }
}
