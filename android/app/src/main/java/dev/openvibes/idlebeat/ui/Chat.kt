package dev.openvibes.idlebeat.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material.icons.rounded.KeyboardArrowRight
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.AssistChipDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.TabRowDefaults
import androidx.compose.material3.TabRowDefaults.tabIndicatorOffset
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.ChatItem
import dev.openvibes.idlebeat.Conversation
import dev.openvibes.idlebeat.Feeds
import dev.openvibes.idlebeat.Files
import dev.openvibes.idlebeat.Message
import dev.openvibes.idlebeat.Screen
import dev.openvibes.idlebeat.Session
import dev.openvibes.idlebeat.Sheet
import dev.openvibes.idlebeat.State
import dev.openvibes.idlebeat.Subagent
import dev.openvibes.idlebeat.agentName
import dev.openvibes.idlebeat.ago
import dev.openvibes.idlebeat.chatItems
import dev.openvibes.idlebeat.folderName
import dev.openvibes.idlebeat.tilde
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val TERMINAL_KEYS = listOf(
    "esc" to "Esc", "up" to "↑", "down" to "↓", "left" to "←", "right" to "→", "enter" to "Enter", "tab" to "Tab",
    "shift-tab" to "⇧Tab", "ctrl-c" to "Ctrl-C", "1" to "1", "2" to "2", "3" to "3", "y" to "y", "n" to "n",
)

@Composable
fun ChatScreen(model: AppModel, server: String, pid: Int, startTab: Int, resumed: Boolean) {
    val board = model.boards[server]
    val session = board?.sessions?.firstOrNull { it.pid == pid }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var convo by remember(pid) { mutableStateOf<Conversation?>(null) }
    var error by remember(pid) { mutableStateOf<String?>(null) }
    var gone by remember(pid) { mutableStateOf(false) }
    var tab by rememberSaveable(pid) { mutableIntStateOf(startTab) }
    var menu by remember { mutableStateOf(false) }
    var stopping by remember { mutableStateOf(false) }
    val pending = remember(pid) { mutableStateListOf<Message>() }
    val state = session?.let { model.pulse(server).state(it, System.currentTimeMillis()) } ?: State.IDLE

    LaunchedEffect(server, pid, resumed) {
        var n = 0
        while (resumed) {
            try {
                val api = model.api(server) ?: break
                val c = api.conversation(pid)
                convo = c
                error = null
                // A message shows as pending until the transcript has it.
                pending.removeAll { p -> c.messages.any { it.role == "user" && it.text.trim() == p.text.trim() } }
            } catch (e: dev.openvibes.idlebeat.ApiException) {
                if (e.code == 404) gone = true else error = e.message
            }
            if (n++ % 3 == 0) { model.refresh(server); Feeds.poll(context, server, pid) }
            delay(3000)
        }
    }

    Column(Modifier.fillMaxSize().statusBarsPadding().imePadding()) {
        // ---- header
        Row(Modifier.fillMaxWidth().padding(end = 4.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { model.back() }) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back") }
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Dot(C.agent(session?.provider ?: convo?.provider.orEmpty()))
                    Spacer(Modifier.width(8.dp))
                    Text(convo?.title?.ifEmpty { null } ?: agentName(session?.provider ?: convo?.provider.orEmpty()),
                        fontWeight = FontWeight.SemiBold, fontSize = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                val sub = listOfNotNull(
                    session?.let { tilde(it.cwd, board.home) },
                    session?.tmux?.ifEmpty { null }?.let { "tmux $it" },
                ).joinToString(" · ")
                Text(sub, color = C.faint, fontSize = 12.sp, fontFamily = Mono, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (session != null) {
                Beat(state)
                Spacer(Modifier.width(6.dp))
                Text(stateLabel(state), fontSize = 13.sp, color = if (state == State.IDLE) C.muted else C.text)
            }
            Box {
                IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "More") }
                DropdownMenu(menu, { menu = false }, containerColor = C.panel2) {
                    DropdownMenuItem({ Text("Export as Markdown") }, {
                        menu = false
                        scope.launch {
                            try {
                                val api = model.api(server) ?: return@launch
                                val link = api.export(pid)
                                val name = link.substringAfterLast('/').ifEmpty { "conversation.md" }
                                val file = java.net.URLDecoder.decode(name, "UTF-8")
                                val uri = Files.save(context, api.absolute(link), file, "text/markdown")
                                model.say("Saved to Downloads/Idlebeat")
                                Files.share(context, uri, "text/markdown", file)
                            } catch (e: Exception) { model.say(e.message ?: "Couldn't export") }
                        }
                    })
                    DropdownMenuItem({ Text("Continue elsewhere") }, { menu = false; model.sheet = Sheet.Handoff(server, pid) })
                    if (session != null) DropdownMenuItem({ Text("Copy folder path") }, {
                        menu = false; copy(context, "Folder", session.cwd); model.say("Folder path copied")
                    })
                    if (session?.tmux?.isNotEmpty() == true) DropdownMenuItem({ Text("Copy attach command") }, {
                        menu = false; copy(context, "Attach", "tmux attach -t ${session.tmux}"); model.say("Attach command copied")
                    })
                    if (session?.managed == true) DropdownMenuItem({ Text("Stop session", color = C.danger) }, { menu = false; stopping = true })
                }
            }
        }

        // ---- tabs
        val subs = convo?.subagents.orEmpty()
        val running = subs.count { it.status == "running" }
        val tabs = buildList {
            add("Chat")
            if (session?.tmux?.isNotEmpty() == true) add("Terminal")
            if (subs.isNotEmpty() || session?.provider == "claude") add(if (subs.isEmpty()) "Subagents" else "Subagents $running/${subs.size}")
        }
        if (tab >= tabs.size) tab = 0
        TabRow(
            selectedTabIndex = tab, containerColor = C.bg, contentColor = C.text,
            indicator = { pos -> TabRowDefaults.SecondaryIndicator(Modifier.tabIndicatorOffset(pos[tab]), color = C.accent) },
            divider = { Box(Modifier.fillMaxWidth().background(C.line).heightIn(1.dp, 1.dp)) },
        ) {
            tabs.forEachIndexed { i, label ->
                Tab(tab == i, { tab = i }, text = { Text(label, color = if (tab == i) C.text else C.muted) })
            }
        }

        Box(Modifier.weight(1f)) {
            when {
                gone -> Notice("This session has ended", "Its process exited. The transcript stays in the CLI's own files on the server.")
                tabs.getOrNull(tab) == "Terminal" && session != null -> Terminal(model, server, session, resumed)
                tabs.getOrNull(tab)?.startsWith("Subagents") == true -> Subagents(subs) { s ->
                    model.open(Screen.Sub(server, pid, s.id, s.description.ifEmpty { s.type }))
                }
                else -> Messages(convo, pending, error, board?.home.orEmpty(),
                    onHandoff = { model.sheet = Sheet.Handoff(server, pid) },
                    onSub = { id -> subs.firstOrNull { it.id == id }?.let { model.open(Screen.Sub(server, pid, it.id, it.description)) } })
            }
        }

        // ---- composer
        if (!gone && tabs.getOrNull(tab)?.startsWith("Subagents") != true) {
            Composer(session, convo) { text ->
                pending += Message("user", text, System.currentTimeMillis() / 1000.0)
                scope.launch {
                    try { model.api(server)?.send(pid, text) } catch (e: Exception) {
                        pending.removeAll { it.text == text }
                        model.say(e.message ?: "Couldn't send")
                    }
                }
            }
        }
    }

    if (stopping && session != null) {
        AlertDialog(
            onDismissRequest = { stopping = false },
            title = { Text("Stop this session?") },
            text = { Text("This ends tmux session ${session.tmux}. Anything ${agentName(session.provider)} was doing stops.") },
            confirmButton = {
                TextButton(onClick = {
                    stopping = false
                    scope.launch {
                        try { model.api(server)?.stop(session.tmux); model.say("Stopped"); model.back() }
                        catch (e: Exception) { model.say(e.message ?: "Couldn't stop it") }
                    }
                }) { Text("Stop", color = C.danger) }
            },
            dismissButton = { TextButton(onClick = { stopping = false }) { Text("Cancel") } },
            containerColor = C.panel,
        )
    }
}

@Composable
fun Notice(title: String, text: String) {
    Column(Modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Text(title, fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
        Text(text, color = C.muted, fontSize = 14.sp, modifier = Modifier.padding(top = 6.dp))
    }
}

@Composable
fun Messages(
    convo: Conversation?, pending: List<Message>, error: String?, home: String,
    onHandoff: (() -> Unit)? = null, onSub: (String) -> Unit = {},
) {
    val items = remember(convo, pending.size) { chatItems(convo?.messages.orEmpty() + pending) }
    val list = rememberLazyListState()
    var stuck by remember { mutableStateOf(true) }   // follow new messages while the user is at the bottom
    LaunchedEffect(list.isScrollInProgress) {
        if (!list.isScrollInProgress) {
            val last = list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            stuck = last >= list.layoutInfo.totalItemsCount - 2
        }
    }
    LaunchedEffect(items.size) { if (stuck && items.isNotEmpty()) list.scrollToItem(items.size + 1) }
    val now = System.currentTimeMillis() / 1000.0
    LazyColumn(
        state = list, modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (convo?.limit?.isNotEmpty() == true) item(key = "limit") {
            Panel(Modifier.fillMaxWidth()) {
                Column(Modifier.background(C.danger.copy(alpha = .08f)).padding(14.dp)) {
                    Text(convo.limit, color = C.danger, fontSize = 14.sp)
                    if (onHandoff != null) TextButton(onClick = onHandoff, contentPadding = PaddingValues(0.dp)) {
                        Text("Continue in another CLI →", color = C.text, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }
        if (convo?.partial == true) item(key = "partial") {
            Text("Older messages aren't shown. ${if (convo.provider == "agy") "agy keeps only your prompts." else ""}",
                color = C.faint, fontSize = 12.5.sp)
        }
        if (error != null) item(key = "err") { Text(error, color = C.danger, fontSize = 13.sp) }
        if (convo != null && items.isEmpty()) item(key = "none") {
            Text("No messages yet. Write the first one below.", color = C.faint, fontSize = 14.sp, modifier = Modifier.padding(20.dp))
        }
        if (convo == null && error == null) item(key = "loading") { Text("Loading the conversation…", color = C.faint) }
        items(items.size, key = { i -> i }) { i ->
            when (val it = items[i]) {
                is ChatItem.Steps -> Steps(it.steps, onSub)
                is ChatItem.Text -> Bubble(it.message, it.message in pending, now)
            }
        }
        item(key = "end") { Spacer(Modifier.heightIn(4.dp)) }
    }
}

@Composable
private fun Bubble(m: Message, pending: Boolean, now: Double) {
    when (m.role) {
        "user" -> Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.CenterEnd) {
            Column(
                Modifier.widthIn(max = 330.dp).clip(RoundedCornerShape(14.dp, 14.dp, 4.dp, 14.dp))
                    .background(C.accent.copy(alpha = .11f))
                    .border(1.dp, C.accent.copy(alpha = .35f), RoundedCornerShape(14.dp, 14.dp, 4.dp, 14.dp))
                    .padding(horizontal = 13.dp, vertical = 9.dp),
                horizontalAlignment = Alignment.End,
            ) {
                SelectionContainer { Text(m.text, fontSize = 15.sp, lineHeight = 21.sp) }
                val meta = listOfNotNull(
                    if (pending) "sending…" else null,
                    if (m.queued) "sent while busy" else null,
                    ago(m.at, now).ifEmpty { null },
                ).joinToString(" · ")
                if (meta.isNotEmpty()) Text(meta, color = C.faint, fontSize = 11.5.sp, modifier = Modifier.padding(top = 3.dp))
            }
        }
        "note" -> Text(m.text, color = if (m.kind == "limit") C.danger else C.muted, fontSize = 13.sp,
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).border(1.dp, C.line, RoundedCornerShape(8.dp)).padding(10.dp))
        else -> Markdown(m.text, modifier = Modifier.fillMaxWidth().padding(end = 12.dp))
    }
}

@Composable
private fun Steps(steps: List<Message>, onSub: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Column {
        Row(
            Modifier.clip(RoundedCornerShape(6.dp)).clickable { open = !open }.padding(vertical = 3.dp, horizontal = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(if (open) Icons.Rounded.KeyboardArrowDown else Icons.Rounded.KeyboardArrowRight, null, tint = C.faint, modifier = Modifier.size(18.dp))
            Text(if (steps.size == 1) "1 step" else "${steps.size} steps", color = C.faint, fontSize = 13.sp, fontFamily = Mono)
            val sub = steps.firstOrNull { it.subagent.isNotEmpty() }
            if (!open && sub != null) Text("  · subagent", color = C.accent.copy(alpha = .8f), fontSize = 13.sp, fontFamily = Mono)
        }
        AnimatedVisibility(open) {
            Column(Modifier.padding(start = 20.dp, top = 2.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                steps.forEach { s ->
                    Text(
                        s.text, fontFamily = Mono, fontSize = 12.5.sp,
                        color = if (s.subagent.isNotEmpty()) C.accent else C.muted,
                        maxLines = 3, overflow = TextOverflow.Ellipsis,
                        modifier = if (s.subagent.isNotEmpty()) Modifier.clickable { onSub(s.subagent) } else Modifier,
                    )
                }
            }
        }
    }
}

@Composable
private fun Composer(session: Session?, convo: Conversation?, send: (String) -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    val canType = session?.tmux?.isNotEmpty() == true
    Column(Modifier.fillMaxWidth().background(C.bg).navigationBarsPadding().padding(horizontal = 12.dp, vertical = 8.dp)) {
        if (!canType) {
            Text(
                if (session == null) "This session has ended."
                else "This session runs in ${session.where.ifEmpty { "the background" }}, not tmux, so Idlebeat can read it but not type into it. " +
                    "Continue elsewhere starts a copy you can talk to.",
                color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(4.dp),
            )
            return@Column
        }
        Row(verticalAlignment = Alignment.Bottom) {
            OutlinedTextField(
                text, { text = it },
                placeholder = { Text("Message ${agentName(session!!.provider)}…") },
                modifier = Modifier.weight(1f).heightIn(min = 52.dp, max = 180.dp),
                shape = RoundedCornerShape(16.dp),
                colors = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = C.line2, focusedBorderColor = C.accent.copy(alpha = .6f)),
            )
            Spacer(Modifier.width(8.dp))
            FilledIconButton(
                onClick = { val t = text.trim(); if (t.isNotEmpty()) { send(t); text = "" } },
                enabled = text.isNotBlank(),
                colors = IconButtonDefaults.filledIconButtonColors(containerColor = C.accent, contentColor = C.accentInk),
                modifier = Modifier.size(52.dp),
            ) { Icon(Icons.AutoMirrored.Rounded.Send, "Send") }
        }
        Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AssistChip(
                onClick = { text = "Send me the file with the Idlebeat send_file tool." },
                label = { Text("Request a file") },
                colors = AssistChipDefaults.assistChipColors(labelColor = C.muted),
            )
            if (convo?.subagents?.any { it.status == "running" } == true) AssistChip(
                onClick = { text = "Stop your running subagents and tell me where they got to." },
                label = { Text("Stop subagents") },
                colors = AssistChipDefaults.assistChipColors(labelColor = C.muted),
            )
        }
    }
}

@Composable
private fun Terminal(model: AppModel, server: String, session: Session, resumed: Boolean) {
    var text by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    val v = rememberScrollState()
    LaunchedEffect(session.pid, resumed) {
        while (resumed) {
            try { text = model.api(server)?.screen(session.pid).orEmpty().trimEnd(); error = null }
            catch (e: Exception) { error = e.message }
            delay(1500)
        }
    }
    LaunchedEffect(text) { v.scrollTo(v.maxValue) }
    Column(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f).fillMaxWidth().background(C.panel).verticalScroll(v).horizontalScroll(rememberScrollState()).padding(12.dp)) {
            SelectionContainer {
                Text(text.ifEmpty { error ?: "Loading the screen…" }, fontFamily = Mono, fontSize = 11.5.sp, lineHeight = 15.sp,
                    color = if (error != null && text.isEmpty()) C.danger else C.text, softWrap = false)
            }
        }
        LazyRow(
            Modifier.fillMaxWidth().padding(vertical = 8.dp),
            contentPadding = PaddingValues(horizontal = 12.dp), horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            items(TERMINAL_KEYS) { (key, label) ->
                OutlinedButton(
                    onClick = { scope.launch { try { model.api(server)?.key(session.pid, key) } catch (e: Exception) { model.say(e.message ?: "Key not sent") } } },
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                    shape = RoundedCornerShape(8.dp),
                ) { Text(label, color = C.text, fontFamily = Mono, fontSize = 13.sp) }
            }
        }
    }
}

@Composable
private fun Subagents(subs: List<Subagent>, open: (Subagent) -> Unit) {
    if (subs.isEmpty()) {
        Notice("No subagents", "When Claude Code hands work to a subagent, it shows up here with its own conversation.")
        return
    }
    val now = System.currentTimeMillis() / 1000.0
    LazyColumn(contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        items(subs, key = { it.id }) { s ->
            Panel(Modifier.fillMaxWidth().clickable { open(s) }) {
                Column(Modifier.padding(14.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Beat(if (s.status == "running") State.WORKING else State.IDLE)
                        Spacer(Modifier.width(8.dp))
                        Text(if (s.status == "running") "Running" else "Done", color = if (s.status == "running") C.accent else C.muted, fontSize = 13.sp)
                        Spacer(Modifier.weight(1f))
                        Text(ago(s.last.takeIf { it > 0 } ?: s.at, now), color = C.faint, fontSize = 12.sp)
                    }
                    Text(s.description.ifEmpty { s.type }, fontWeight = FontWeight.SemiBold, fontSize = 15.5.sp, modifier = Modifier.padding(top = 6.dp))
                    Text(listOf(s.type, s.model, if (s.background) "background" else "").filter { it.isNotEmpty() }.joinToString(" · "),
                        color = C.faint, fontSize = 12.5.sp, fontFamily = Mono)
                    if (s.prompt.isNotEmpty()) Text(s.prompt, color = C.muted, fontSize = 13.5.sp, maxLines = 3,
                        overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 6.dp))
                }
            }
        }
        item {
            Text("Subagents can't be stopped from outside. \"Stop subagents\" in the chat asks the session to stop them.",
                color = C.faint, fontSize = 12.5.sp, modifier = Modifier.padding(4.dp))
        }
    }
}

/** One subagent's own conversation, read-only. */
@Composable
fun SubScreen(model: AppModel, server: String, pid: Int, id: String, title: String, resumed: Boolean) {
    var convo by remember { mutableStateOf<Conversation?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(id, resumed) {
        while (resumed) {
            try { convo = model.api(server)?.conversation(pid, id); error = null } catch (e: Exception) { error = e.message }
            delay(4000)
        }
    }
    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        Row(Modifier.fillMaxWidth().padding(end = 12.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { model.back() }) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back") }
            Column(Modifier.weight(1f)) {
                Text(title, fontWeight = FontWeight.SemiBold, fontSize = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text("Subagent · read-only", color = C.faint, fontSize = 12.sp)
            }
        }
        Box(Modifier.fillMaxWidth().background(C.line).heightIn(1.dp, 1.dp))
        Box(Modifier.weight(1f).navigationBarsPadding()) { Messages(convo, emptyList(), error, "") }
    }
}
