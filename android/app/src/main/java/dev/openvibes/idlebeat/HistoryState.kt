package dev.openvibes.idlebeat

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/** The list of earlier sessions on one server: its filters and the pages loaded so far. */
class HistoryState {
    var agent by mutableStateOf("")
    var query by mutableStateOf("")
    var oneShot by mutableStateOf(false)

    val items = mutableStateListOf<Past>()
    var counts by mutableStateOf<Map<String, Int>>(emptyMap())
    var hidden by mutableStateOf(0)
    var more by mutableStateOf(false)
    var loading by mutableStateOf(false)
    var loaded by mutableStateOf(false)
    var error by mutableStateOf<String?>(null)
    var at = 0L
    var filters = ""   // the ones the list was loaded with
    private var ask = 0

    val all get() = counts.values.sum()

    suspend fun load(api: Api, next: Boolean = false) {
        val mine = ++ask
        loading = true
        try {
            val page = api.history(agent, query.trim(), oneShot, if (next) items.size else 0)
            if (mine != ask) return
            if (!next) items.clear()
            val have = items.mapTo(HashSet()) { it.key }
            items += page.items.filter { it.key !in have }
            counts = page.counts
            hidden = page.hidden
            more = page.more && page.items.isNotEmpty()
            error = null
            loaded = true
            at = System.currentTimeMillis()
        } catch (e: ApiException) {
            if (mine != ask) return
            error = if (e.message.orEmpty().contains("unknown endpoint", ignoreCase = true))
                "Update Idlebeat on ${api.server.name} to see its earlier sessions." else e.message
            more = false
        } finally {
            if (mine == ask) loading = false
        }
    }
}
