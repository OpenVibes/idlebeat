package dev.openvibes.idlebeat.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.Dashboard
import dev.openvibes.idlebeat.HistoryState
import dev.openvibes.idlebeat.Past
import dev.openvibes.idlebeat.ago
import dev.openvibes.idlebeat.dayOf
import dev.openvibes.idlebeat.folderName
import dev.openvibes.idlebeat.modelWords
import dev.openvibes.idlebeat.plural
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** Every conversation the agents on a server have kept, newest first. */
@Composable
fun HistoryList(model: AppModel, server: String, board: Dashboard, state: HistoryState, open: (Past) -> Unit) {
    val zone = ZoneId.systemDefault()
    val today = LocalDate.now()
    LaunchedEffect(server, state.agent, state.query, state.oneShot) {
        // Opened again within a few seconds with the same filters: what is there will do.
        val filters = "${state.agent}|${state.query}|${state.oneShot}"
        if (state.loaded && filters == state.filters && System.currentTimeMillis() - state.at < 5000) return@LaunchedEffect
        if (state.loaded && state.filters.substringAfter('|') != filters.substringAfter('|')) delay(250)   // still typing
        state.filters = filters
        model.api(server)?.let { state.load(it) }
    }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 120.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item(key = "head") {
            Column(Modifier.padding(start = 4.dp, top = 12.dp, bottom = 4.dp)) {
                Kicker(board.host.substringBefore('.'))
                Text(
                    buildAnnotatedString {
                        withStyle(SpanStyle(color = C.accent)) { append(if (state.loaded) "${state.all}" else "–") }
                        append(if (state.all == 1) " earlier session" else " earlier sessions")
                    },
                    style = MaterialTheme.typography.headlineMedium, modifier = Modifier.padding(top = 2.dp),
                )
                Text("Open one to read it, or to carry on in any agent.", color = C.muted, fontSize = 15.sp)
            }
        }
        item(key = "search") { SearchField(state.query, "What was asked, folder, model…") { state.query = it } }
        item(key = "filters") {
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                item { FilterChip(state.agent.isEmpty(), { state.agent = "" }, { Text("All ${state.all}") }, colors = chipColors()) }
                items(board.agents.filter { a -> a.id == state.agent || (state.counts[a.id] ?: 0) > 0 }, key = { it.id }) { a ->
                    FilterChip(state.agent == a.id, { state.agent = if (state.agent == a.id) "" else a.id },
                        { Text("${a.short} ${state.counts[a.id] ?: 0}") }, leadingIcon = { Dot(C.of(a), 8.dp) }, colors = chipColors())
                }
                if (state.hidden > 0 || state.oneShot) item {
                    FilterChip(state.oneShot, { state.oneShot = !state.oneShot },
                        { Text(if (state.oneShot) "With one-shot runs" else "+ " + plural(state.hidden, "one-shot run", "one-shot runs")) }, colors = chipColors())
                }
            }
        }
        val error = state.error
        when {
            error != null -> item(key = "error") { Blank("No answer", error) }
            !state.loaded -> item(key = "loading") { Text("Looking through every agent's sessions…", color = C.faint, modifier = Modifier.padding(4.dp)) }
            state.items.isEmpty() -> item(key = "empty") {
                if (state.query.isNotEmpty() || state.agent.isNotEmpty()) Blank("No matches", "No earlier session matches.")
                else Blank("Nothing here yet", "Sessions show up here once an agent has said something.")
            }
        }
        var day = ""
        for (s in state.items) {
            val on = dayOf(s.updated, today, zone)
            if (on != day) {
                day = on
                item(key = "d:$on") { Text(on, fontWeight = FontWeight.SemiBold, fontSize = 16.sp, modifier = Modifier.padding(start = 4.dp, top = 8.dp)) }
            }
            item(key = s.key) { PastCard(s, board, zone) { open(s) } }
        }
        if (state.more) item(key = "more:${state.items.size}") {
            Text("Loading more…", color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(8.dp))
            LaunchedEffect(Unit) { model.api(server)?.let { state.load(it, next = true) } }
        }
    }
}

@Composable
private fun Blank(title: String, text: String) {
    Panel(Modifier.fillMaxWidth()) {
        Column(Modifier.fillMaxWidth().padding(28.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Text(title, fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
            Text(text, color = C.muted, fontSize = 14.sp, modifier = Modifier.padding(top = 4.dp))
        }
    }
}

private val DAY = DateTimeFormatter.ofPattern("d MMM")

@Composable
private fun PastCard(s: Past, board: Dashboard, zone: ZoneId, open: () -> Unit) {
    val agent = board.agent(s.provider)
    val now = System.currentTimeMillis() / 1000.0
    Box(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(C.panel).border(1.dp, C.line, RoundedCornerShape(12.dp)).clickable(onClick = open)
    ) {
        Column(Modifier.padding(14.dp).alpha(if (s.oneShot) .75f else 1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Dot(C.of(agent))
                Spacer(Modifier.width(9.dp))
                Text(s.title.ifEmpty { s.prompt }.ifEmpty { agent.name + " session" }, fontWeight = FontWeight.SemiBold, fontSize = 15.5.sp, maxLines = 1,
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                Spacer(Modifier.width(10.dp))
                Text(if (now - s.updated < 86400) ago(s.updated, now) else Instant.ofEpochSecond(s.updated.toLong()).atZone(zone).format(DAY),
                    color = C.faint, fontSize = 12.5.sp)
            }
            Column(Modifier.padding(start = 18.dp, top = 4.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (s.prompt.isNotEmpty() && s.prompt != s.title && s.title.isNotEmpty()) Text(s.prompt, color = C.muted, fontSize = 13.5.sp, maxLines = 1,
                    overflow = TextOverflow.Ellipsis)
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(listOf(agent.short, modelWords(s.modelName, s.effort), folderName(s.cwd)).filter { it.isNotEmpty() }.joinToString(" · "),
                        color = C.faint, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                    if (s.pid != 0) Tag("Running", C.accent, C.accent.copy(alpha = .4f)) else if (s.oneShot) Tag("One-shot")
                    Meter(s.context, width = 34.dp)
                }
            }
        }
    }
}
