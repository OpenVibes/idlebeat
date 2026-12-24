package dev.openvibes.idlebeat.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.Dashboard
import dev.openvibes.idlebeat.Feeds
import dev.openvibes.idlebeat.Job
import dev.openvibes.idlebeat.Ref
import dev.openvibes.idlebeat.Screen
import dev.openvibes.idlebeat.Session
import dev.openvibes.idlebeat.Sheet
import dev.openvibes.idlebeat.State
import dev.openvibes.idlebeat.bytes
import dev.openvibes.idlebeat.duration
import dev.openvibes.idlebeat.folderName
import dev.openvibes.idlebeat.groupByFolder
import dev.openvibes.idlebeat.matches
import dev.openvibes.idlebeat.modelWords
import dev.openvibes.idlebeat.plural
import dev.openvibes.idlebeat.tilde
import dev.openvibes.idlebeat.whereLines
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

fun copy(context: Context, label: String, text: String) {
    context.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText(label, text))
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun BoardScreen(model: AppModel, server: String, resumed: Boolean) {
    val board = model.boards[server]
    val error = model.errors[server]
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var refreshing by remember { mutableStateOf(false) }
    var updated by remember { mutableLongStateOf(0L) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var filter by rememberSaveable { mutableStateOf("all") }
    var query by rememberSaveable { mutableStateOf("") }
    var searching by rememberSaveable { mutableStateOf(false) }
    var stopping by remember { mutableStateOf<Session?>(null) }
    val earlier = board?.operator == true && model.views[server] == 1
    val hierarchy = board?.operator == true && model.views[server] == 2
    val history = model.history(server)

    suspend fun refresh() {
        if (model.refresh(server) != null) updated = System.currentTimeMillis()
        if (model.views[server] == 2) model.loadCrew(server)
        now = System.currentTimeMillis()
    }
    LaunchedEffect(server, resumed, hierarchy) {
        while (resumed) {
            refresh()
            Feeds.poll(context)
            delay(if (model.boards[server]?.jobs.isNullOrEmpty()) 7000 else 2500)
        }
    }

    val pulse = model.pulse(server)
    val states = board?.sessions?.associate { it.pid to pulse.state(it, now) } ?: emptyMap()
    board?.let { pulse.forget(it.sessions.map { s -> s.pid }.toSet()) }

    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().statusBarsPadding()) {
            TopBar(model, server, board, error, updated, now)
            if (board?.operator == true) Views(board.sessions.size, history.all, model.views[server] ?: 0) { model.views[server] = it }
            PullToRefreshBox(
                isRefreshing = refreshing,
                onRefresh = {
                    scope.launch {
                        refreshing = true
                        refresh()
                        if (earlier) model.api(server)?.let { history.load(it) }
                        refreshing = false
                    }
                },
                modifier = Modifier.fillMaxSize(),
            ) {
                if (hierarchy) Hierarchy(model, server, board!!, now)
                else if (earlier) HistoryList(model, server, board!!, history) { model.openPast(server, it) }
                else LazyColumn(
                    Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = 120.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    val sessions = board?.sessions.orEmpty()
                        .filter { filter == "all" || it.provider == filter }
                        .filter { matches(it, query, board?.home.orEmpty(), board!!.agent(it.provider).name) }
                    item(key = "head") { Headline(board, states) }
                    if (error != null) item(key = "error") { ErrorCard(error, board != null) }
                    board?.jobs?.forEach { job -> item(key = "j:" + job.id) { JobLine(board, job, now) } }
                    if (board != null && board.sessions.isNotEmpty()) {
                        item(key = "filters") {
                            Filters(board, filter, { filter = it }, searching, { searching = !searching; if (!searching) query = "" })
                        }
                        if (searching) item(key = "search") { SearchField(query, "Folder, model, tmux, prompt…") { query = it } }
                    }
                    if (board != null && sessions.isEmpty()) item(key = "empty") { Empty(board, query.isNotEmpty() || filter != "all") }
                    val groups = if (model.store.grouping) groupByFolder(sessions) else listOf(dev.openvibes.idlebeat.Group("", sessions))
                    for (g in groups) {
                        if (g.folder.isNotEmpty()) item(key = "g:" + g.folder) {
                            Row(Modifier.padding(top = 10.dp, start = 4.dp), verticalAlignment = Alignment.Bottom) {
                                Text(folderName(g.folder), fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
                                Spacer(Modifier.width(8.dp))
                                Text(tilde(g.folder, board?.home.orEmpty()), fontFamily = Mono, fontSize = 12.sp, color = C.faint,
                                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                        }
                        items(g.sessions, key = { "s:${it.pid}" }) { s ->
                            val ref = Ref(s.pid)
                            SessionCard(
                                s, states[s.pid] ?: State.IDLE, board!!, showFolder = !model.store.grouping,
                                onOpen = {
                                    if (board.operator) model.open(Screen.Chat(server, ref))
                                    else model.say("Viewer keys see the list only. Use an operator key to open chats.")
                                },
                            ) { close ->
                                if (board.operator) {
                                    MenuItem("Open", close) { model.open(Screen.Chat(server, ref)) }
                                    MenuItem("Continue in another agent", close) { model.sheet = Sheet.CarryOn(server, ref, other = true) }
                                    if (s.canSwitch) MenuItem("Change model", close) { model.sheet = Sheet.SwitchModel(server, s.pid) }
                                    if (board.agents.any { it.summarise }) MenuItem("Compact", close) { model.sheet = Sheet.Compact(server, ref) }
                                }
                                MenuItem("Copy folder path", close) { copy(context, "Folder", s.cwd); model.say("Folder path copied") }
                                if (s.tmux.isNotEmpty()) MenuItem("Copy attach command", close) {
                                    copy(context, "Attach", "tmux attach -t ${s.tmux}"); model.say("Attach command copied")
                                }
                                if (board.operator && s.managed) MenuItem("Stop", close, C.danger) { stopping = s }
                            }
                        }
                    }
                }
            }
        }
        if (board?.operator == true) {
            ExtendedFloatingActionButton(
                onClick = { model.sheet = Sheet.NewSession(server) },
                icon = { Icon(Icons.Rounded.Add, null) },
                text = { Text("New session", fontWeight = FontWeight.SemiBold) },
                containerColor = C.accent, contentColor = C.accentInk,
                modifier = Modifier.align(Alignment.BottomEnd).navigationBarsPadding().padding(20.dp),
            )
        }
    }

    stopping?.let { s ->
        AlertDialog(
            onDismissRequest = { stopping = null },
            title = { Text("Stop ${model.agent(server, s.provider).name}?") },
            text = { Text("This ends tmux session ${s.tmux} in ${tilde(s.cwd, board?.home.orEmpty())}. Anything it was doing stops.") },
            confirmButton = {
                TextButton(onClick = {
                    stopping = null
                    scope.launch {
                        try {
                            model.api(server)?.stop(s.tmux)
                            model.say("Stopped ${s.tmux}")
                            model.refresh(server)
                        } catch (e: Exception) { model.say(e.message ?: "Couldn't stop it") }
                    }
                }) { Text("Stop", color = C.danger) }
            },
            dismissButton = { TextButton(onClick = { stopping = null }) { Text("Cancel") } },
            containerColor = C.panel,
        )
    }
}

@Composable
fun MenuItem(text: String, close: () -> Unit, color: androidx.compose.ui.graphics.Color = C.text, run: () -> Unit) =
    DropdownMenuItem({ Text(text, color = color) }, { close(); run() })

/** Running sessions, the hierarchy, or earlier sessions. */
@Composable
private fun Views(running: Int, earlier: Int, shown: Int, pick: (Int) -> Unit) {
    Column {
        Row(Modifier.padding(horizontal = 8.dp)) {
            for ((i, name, n) in listOf(Triple(0, "Running", running), Triple(2, "Hierarchy", 0), Triple(1, "Earlier", earlier))) {
                val on = shown == i
                Column(
                    Modifier.clip(RoundedCornerShape(8.dp)).selectable(on, role = Role.Tab) { pick(i) }.width(IntrinsicSize.Max),
                ) {
                    Row(Modifier.padding(horizontal = 12.dp, vertical = 11.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(name, fontWeight = FontWeight.SemiBold, fontSize = 15.sp, color = if (on) C.text else C.muted)
                        if (n > 0) Text("  $n", fontSize = 13.sp, color = C.faint)
                    }
                    Box(Modifier.padding(horizontal = 12.dp).fillMaxWidth().height(2.dp).background(if (on) C.accent else C.bg))
                }
            }
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(C.line))
    }
}

/** A session being compacted by the server. */
@Composable
private fun JobLine(board: Dashboard, job: Job, now: Long) {
    Panel(Modifier.fillMaxWidth()) {
        Row(Modifier.padding(horizontal = 14.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Beat(State.WORKING)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text("Compacting ${job.title.ifEmpty { board.agent(job.provider).name + " session" }}", fontWeight = FontWeight.SemiBold, fontSize = 14.5.sp,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (job.stage.isNotEmpty()) Text(job.stage, color = C.muted, fontSize = 13.sp)
            }
            Text(duration((now / 1000.0 - job.started).toLong()), color = C.faint, fontSize = 13.sp)
        }
    }
}

@Composable
private fun TopBar(model: AppModel, server: String, board: Dashboard?, error: String?, updated: Long, now: Long) {
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 6.dp, bottom = 2.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(
            Modifier.weight(1f).clip(RoundedCornerShape(8.dp))
                .clickable(enabled = model.servers.size > 1) { model.stack.clear(); model.stack += Screen.Servers }
                .padding(vertical = 4.dp)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(8.dp).clip(RoundedCornerShape(4.dp)).background(if (error != null) C.danger else if (board != null) C.accent else C.faint))
                Spacer(Modifier.width(8.dp))
                Text(model.serverName(server), fontWeight = FontWeight.SemiBold, fontSize = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            val age = if (updated == 0L) "connecting…" else ((now - updated) / 1000).let { if (it < 10) "updated just now" else "updated ${duration(it)} ago" }
            Text(if (error != null && board != null) "offline · last $age" else age, color = C.faint, fontSize = 12.sp)
        }
        if (board?.operator == true) {
            IconButton(onClick = { model.open(Screen.Agents(server)) }) { Icon(Icons.Outlined.Tune, "Agents") }
            // The badge sits outside the button, which would cut it off.
            BadgedBox(badge = {
                if (board.unseen > 0) Badge(Modifier.offset((-14).dp, 10.dp), containerColor = C.accent, contentColor = C.accentInk) { Text("${board.unseen}") }
            }) {
                IconButton(onClick = { model.open(Screen.Inbox(server)) }) { Icon(Icons.Outlined.Inbox, "Files from your agents") }
            }
        }
        IconButton(onClick = { model.open(Screen.Settings) }) { Icon(Icons.Outlined.Settings, "Settings") }
    }
}

@Composable
private fun Headline(board: Dashboard?, states: Map<Int, State>) {
    Column(Modifier.padding(start = 4.dp, top = 12.dp, bottom = 4.dp)) {
        Kicker(board?.host?.substringBefore('.') ?: "Connecting")
        val n = board?.sessions?.size ?: 0
        Text(
            buildAnnotatedString {
                withStyle(SpanStyle(color = C.accent)) { append(if (board == null) "–" else "$n") }
                append(if (n == 1) " agent running" else " agents running")
            },
            style = MaterialTheme.typography.headlineMedium, modifier = Modifier.padding(top = 2.dp),
        )
        if (board != null) {
            val working = states.values.count { it == State.WORKING }
            val waiting = states.values.count { it == State.WAITING }
            val idle = n - working - waiting
            val folders = board.sessions.map { it.cwd }.distinct().size
            Text(
                buildAnnotatedString {
                    if (n == 0) append("Nothing is running right now.")
                    else {
                        withStyle(SpanStyle(color = C.text, fontWeight = FontWeight.SemiBold)) { append("$working working") }
                        if (waiting > 0) { append(", "); withStyle(SpanStyle(color = C.waiting)) { append(if (waiting == 1) "1 needs you" else "$waiting need you") } }
                        append(", $idle idle, in $folders folder" + if (folders == 1) "." else "s.")
                    }
                },
                color = C.muted, fontSize = 15.sp,
            )
        }
    }
}

@Composable
private fun Filters(board: Dashboard, filter: String, set: (String) -> Unit, searching: Boolean, toggleSearch: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        LazyRow(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                FilterChip(filter == "all", { set("all") }, { Text("All ${board.sessions.size}") }, colors = chipColors())
            }
            items(board.agents.filter { a -> a.id == filter || board.sessions.any { it.provider == a.id } }, key = { it.id }) { a ->
                FilterChip(
                    filter == a.id, { set(if (filter == a.id) "all" else a.id) },
                    { Text("${a.short} ${board.sessions.count { it.provider == a.id }}") },
                    leadingIcon = { Dot(C.of(a), 8.dp) },
                    colors = chipColors(),
                )
            }
        }
        IconButton(onClick = toggleSearch) { Icon(if (searching) Icons.Rounded.Close else Icons.Outlined.Search, "Search") }
    }
}

@Composable
private fun ErrorCard(text: String, stale: Boolean) {
    Panel(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(14.dp)) {
            Text(if (stale) "Can't refresh" else "Can't connect", color = C.danger, fontWeight = FontWeight.SemiBold)
            Text(text, color = C.muted, fontSize = 14.sp)
            Text("Pull down to try again. Idlebeat keeps trying every few seconds.", color = C.faint, fontSize = 12.5.sp)
        }
    }
}

@Composable
private fun Empty(board: Dashboard, filtered: Boolean) {
    Panel(Modifier.fillMaxWidth().padding(top = 8.dp)) {
        Column(Modifier.fillMaxWidth().padding(28.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Text("z  z  z", fontFamily = Mono, color = C.faint, fontSize = 20.sp)
            Spacer(Modifier.height(8.dp))
            Text(if (filtered) "Nothing matches" else "No agents running", fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
            Text(
                if (filtered) "Clear the search or the agent filter."
                else "Agent sessions on ${board.host.substringBefore('.')} show up here as soon as they start.",
                color = C.muted, fontSize = 14.sp, modifier = Modifier.padding(top = 4.dp),
            )
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SessionCard(s: Session, state: State, board: Dashboard, showFolder: Boolean, onOpen: () -> Unit, menu: @Composable (close: () -> Unit) -> Unit) {
    var menuOpen by remember { mutableStateOf(false) }
    val agent = board.agent(s.provider)
    val edge = when (state) { State.WORKING -> C.accent; State.WAITING -> C.waiting; State.IDLE -> C.line }
    Box(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(C.panel)
            .border(1.dp, if (state == State.IDLE) C.line else edge.copy(alpha = 0.45f), RoundedCornerShape(12.dp))
            .clickable(onClick = onOpen)
            .animateContentSize()
    ) {
        Column(Modifier.padding(start = 14.dp, end = 4.dp, top = 4.dp, bottom = 13.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Dot(C.of(agent))
                Spacer(Modifier.width(9.dp))
                Text(agent.name, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
                val words = modelWords(s.modelName, s.effort)
                Text(if (words.isEmpty()) "" else "  $words", color = C.faint, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f))
                Beat(state)
                Spacer(Modifier.width(7.dp))
                Text(stateLabel(state), color = if (state == State.IDLE) C.muted else C.text, fontSize = 13.5.sp)
                Box {
                    IconButton(onClick = { menuOpen = true }) { Icon(Icons.Outlined.MoreVert, "More", tint = C.muted) }
                    DropdownMenu(menuOpen, { menuOpen = false }, containerColor = C.panel2) { menu { menuOpen = false } }
                }
            }
            Column(Modifier.padding(start = 18.dp, end = 10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (s.title.isNotEmpty() || s.prompt.isNotEmpty()) Column {
                    if (s.title.isNotEmpty()) Text(s.title, fontSize = 14.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    if (s.prompt.isNotEmpty()) Text(s.prompt, color = C.muted, fontSize = 13.5.sp, maxLines = if (s.title.isEmpty()) 2 else 1,
                        overflow = TextOverflow.Ellipsis)
                }
                val (where, detail) = whereLines(s)
                Text(
                    buildAnnotatedString {
                        append(where)
                        withStyle(SpanStyle(color = C.faint)) { append("  ·  " + if (showFolder) tilde(s.cwd, board.home) else detail) }
                    },
                    color = C.muted, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                )
                FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Meter(s.context, Modifier.align(Alignment.CenterVertically))
                    Text(duration(s.age), color = C.muted, fontSize = 12.5.sp)
                    Text(bytes(s.rss), color = C.muted, fontSize = 12.5.sp)
                    if (s.cpu >= 1) Text("${s.cpu.toInt()}% CPU", color = C.faint, fontSize = 12.5.sp)
                    if (s.subagents > 0) Tag(plural(s.subagents, "subagent", "subagents"), C.accent, C.accent.copy(alpha = .4f))
                    if (s.sandboxed) Tag("Sandboxed")
                    if (s.mode == "headless") Tag("One-shot")
                }
            }
        }
    }
}
