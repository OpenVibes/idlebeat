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
    data class Chat(val server: String, val pid: Int, val tab: Int = 0) : Screen()
    data class Sub(val server: String, val pid: Int, val id: String, val title: String) : Screen()
    data class Inbox(val server: String) : Screen()
    data object Settings : Screen()
}

/** Sheets and dialogs that float over a screen. */
sealed class Sheet {
    data class AddServer(val pairing: Pairing? = null, val edit: Server? = null) : Sheet()
    data class NewSession(val server: String) : Sheet()
    data class Handoff(val server: String, val pid: Int) : Sheet()
}

class AppModel(app: Application) : AndroidViewModel(app) {
    val store = Store(app)
    val stack = mutableStateListOf<Screen>()
    var sheet by mutableStateOf<Sheet?>(null)
    var toast by mutableStateOf<String?>(null)

    /** The newest dashboard of each server, and why the last refresh failed. */
    val boards = mutableStateMapOf<String, Dashboard>()
    val errors = mutableStateMapOf<String, String>()
    val pulses = HashMap<String, Pulse>()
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

    fun say(text: String) {
        toast = text
        viewModelScope.launch {
            delay(3500)
            if (toast == text) toast = null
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
            d
        } catch (e: ApiException) {
            errors[server] = when (e.code) {
                401 -> "This key isn't valid on ${api.server.name}. Edit the server to enter a new one."
                else -> e.message ?: "Something went wrong"
            }
            null
        }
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

    /** After a start or a hand-over, open the new session as soon as it shows up in the list. */
    fun openWhenListed(server: String, tmux: String) = viewModelScope.launch {
        repeat(10) {
            val s = refresh(server)?.sessions?.firstOrNull { it.tmux == tmux }
            if (s != null) { open(Screen.Chat(server, s.pid)); return@launch }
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
