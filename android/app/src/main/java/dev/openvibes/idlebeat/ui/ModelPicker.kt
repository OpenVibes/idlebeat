package dev.openvibes.idlebeat.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.Choice
import dev.openvibes.idlebeat.Now
import dev.openvibes.idlebeat.Offer
import dev.openvibes.idlebeat.chosenModel
import dev.openvibes.idlebeat.effortsFor
import dev.openvibes.idlebeat.modelGroups
import dev.openvibes.idlebeat.settled
import dev.openvibes.idlebeat.tokens
import dev.openvibes.idlebeat.usualEffort
import kotlinx.coroutines.delay

/**
 * What is picked in a [ModelPicker]. With [now], the model and effort start as "leave it as it is".
 * Otherwise they start at [start]; [called] is what its model is called, for one the agent doesn't list.
 */
class Picked(val agent: String, val now: Now?, val start: Choice, private val called: String) {
    var model by mutableStateOf(if (now != null) null else start.model.orEmpty())
    var effort by mutableStateOf(if (now != null) null else start.effort.orEmpty())

    fun choice(offer: Offer) = settled(offer, model, effort, now)
    fun nameOf(id: String) = if (id == start.model && called.isNotEmpty()) called else id
}

fun AppModel.offer(server: String, agent: String) = catalogs[server]?.offers?.get(agent) ?: Offer()

/** Remembers a pick for one agent: another agent starts afresh, with what was used last time. */
@Composable
fun rememberPicked(model: AppModel, server: String, agent: String, now: Now? = null, start: Choice? = null, called: String = ""): Picked =
    remember(agent, now) { Picked(agent, now, start ?: model.store.usual(server, agent), if (start != null) called else "") }

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ModelPicker(model: AppModel, server: String, picked: Picked) {
    val offer = model.offer(server, picked.agent)
    var choosing by remember { mutableStateOf(false) }
    LaunchedEffect(server, picked.agent) {
        model.loadCatalog(server)
        repeat(8) {   // some CLIs take a while to say which models they have
            if (!model.offer(server, picked.agent).asking) return@LaunchedEffect
            delay(4000)
            model.loadCatalog(server, force = true)
        }
    }
    val info = chosenModel(offer, picked.model, picked.now)
    val usual = offer.models.firstOrNull { it.id == offer.model }?.name ?: offer.model
    val name = when (picked.model) {
        null -> picked.now?.name.orEmpty().ifEmpty { "As it is" }
        "" -> if (usual.isEmpty()) "Default" else "Default ($usual)"
        else -> info?.name ?: picked.nameOf(picked.model!!)
    }
    val about = listOf(info?.note.orEmpty(), info?.window?.takeIf { it > 0 }?.let { tokens(it) + " context" }.orEmpty()).filter { it.isNotEmpty() }
    Label("Model")
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).border(1.dp, C.line2, RoundedCornerShape(12.dp)).clickable { choosing = true }
            .padding(start = 14.dp, end = 10.dp, top = 11.dp, bottom = 11.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(name, fontSize = 15.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (about.isNotEmpty()) Text(about.joinToString(" · "), color = C.faint, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Icon(Icons.Rounded.KeyboardArrowDown, "Choose a model", tint = C.muted)
    }

    val levels = effortsFor(offer, picked.model, picked.now)
    if (levels.isNotEmpty()) {
        Label("Effort")
        // As it is (null), the agent's default (""), then each level. A session's own level counts as "as it is".
        val std = usualEffort(offer, picked.model, picked.now)
        val effort = picked.choice(offer).effort
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (picked.now != null && picked.now.effort.isEmpty()) EffortChip("As it is", effort == null) { picked.effort = null }
            EffortChip(if (std.isEmpty()) "Default" else "Default ($std)", effort == "") { picked.effort = "" }
            for (level in levels) {
                val own = picked.now?.effort == level
                EffortChip(level, effort == level || (own && effort == null)) { picked.effort = if (own) null else level }
            }
        }
    }
    if (choosing) ModelDialog(offer, picked, usual) { choosing = false }
}

@Composable
private fun EffortChip(text: String, on: Boolean, pick: () -> Unit) = FilterChip(on, pick, { Text(text) }, colors = chipColors())

@Composable
private fun ModelDialog(offer: Offer, picked: Picked, usual: String, close: () -> Unit) {
    var query by remember { mutableStateOf("") }
    fun use(id: String?) { picked.model = id; close() }
    val typed = query.trim()
    val groups = modelGroups(offer.models, query)
    Dialog(close, DialogProperties(usePlatformDefaultWidth = false)) {
        Column(
            Modifier.padding(horizontal = 16.dp, vertical = 24.dp).imePadding().fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(C.panel)
                .border(1.dp, C.line2, RoundedCornerShape(16.dp)).padding(16.dp)
        ) {
            Text("Model", fontWeight = FontWeight.Bold, fontSize = 20.sp, modifier = Modifier.padding(bottom = 12.dp))
            SearchField(query, if (offer.models.isEmpty()) "Type a model's name" else "Find one, or type a name") { query = it }
            LazyColumn(Modifier.padding(top = 8.dp).heightIn(max = 460.dp)) {
                if (typed.isEmpty()) {
                    if (picked.now != null) item { Line("Keep ${picked.now.name.ifEmpty { "the current one" }}", "", picked.model == null) { use(null) } }
                    item { Line(if (usual.isEmpty()) "Default" else "Default ($usual)", "The CLI's own choice", picked.model == "") { use("") } }
                    val first = picked.start.model.orEmpty()
                    if (picked.now == null && first.isNotEmpty() && offer.models.none { it.id == first }) item {
                        Line(picked.nameOf(first), "As before", picked.model == first) { use(first) }
                    }
                } else if (offer.models.none { it.id.equals(typed, true) }) item { Line("Use “$typed”", "As the CLI spells it", picked.model == typed) { use(typed) } }
                for ((group, models) in groups) {
                    if (group.isNotEmpty()) item(key = "g:$group") { Kicker(group, Modifier.padding(start = 10.dp, top = 14.dp, bottom = 4.dp)) }
                    items(models, key = { it.id }) { m ->
                        Line(m.name, listOf(m.note, if (m.window > 0) tokens(m.window) + " context" else "").filter { it.isNotEmpty() }.joinToString(" · "),
                            picked.model == m.id) { use(m.id) }
                    }
                }
                if (offer.asking && offer.models.isEmpty()) item { Text("Asking the CLI for its models…", color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(10.dp)) }
            }
        }
    }
}

@Composable
private fun Line(name: String, about: String, on: Boolean, pick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(if (on) C.panel2 else C.panel).clickable(onClick = pick)
            .heightIn(min = 48.dp).padding(horizontal = 10.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(name, fontSize = 15.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (about.isNotEmpty()) Text(about, color = C.faint, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (on) Icon(Icons.Rounded.Check, "Chosen", tint = C.accent, modifier = Modifier.size(20.dp)) else Spacer(Modifier.size(20.dp))
    }
}
