package dev.openvibes.idlebeat.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.collectIsDraggedAsState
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
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.AssistChipDefaults
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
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
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.Agent
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.ChatItem
import dev.openvibes.idlebeat.Conversation
import dev.openvibes.idlebeat.Feeds
import dev.openvibes.idlebeat.Files
import dev.openvibes.idlebeat.Message
import dev.openvibes.idlebeat.Ref
import dev.openvibes.idlebeat.Screen
import dev.openvibes.idlebeat.Session
import dev.openvibes.idlebeat.Sheet
import dev.openvibes.idlebeat.State
import dev.openvibes.idlebeat.Subagent
import dev.openvibes.idlebeat.Subject
import dev.openvibes.idlebeat.Way
import dev.openvibes.idlebeat.ago
import dev.openvibes.idlebeat.chatItems
import dev.openvibes.idlebeat.modelWords
import dev.openvibes.idlebeat.tilde
import dev.openvibes.idlebeat.waysTo
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val TERMINAL_KEYS = listOf(
    "esc" to "Esc", "up" to "↑", "down" to "↓", "left" to "←", "right" to "→", "enter" to "Enter", "tab" to "Tab",
    "shift-tab" to "⇧Tab", "ctrl-c" to "Ctrl-C", "1" to "1", "2" to "2", "3" to "3", "y" to "y", "n" to "n",
)

/** One session: its conversation, its terminal, its subagents. An earlier session has no terminal, and can be reopened. */
@Composable
fun ChatScreen(model: AppModel, server: String, ref: Ref, startTab: Int, resumed: Boolean) {
    val board = model.boards[server]
    val session = if (ref.running) model.session(server, ref.pid) else null
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val at = server to ref
    val convo = model.convos[at]
    var error by remember(ref) { mutableStateOf<String?>(null) }
    var gone by remember(ref) { mutableStateOf(false) }
    var tab by rememberSaveable(ref.toString()) { mutableIntStateOf(startTab) }
    var menu by remember { mutableStateOf(false) }
    var stopping by remember { mutableStateOf(false) }
    val pending = remember(ref) { mutableStateListOf<Message>() }
    val subject = model.subject(server, ref)
    val agent = model.agent(server, subject?.provider.orEmpty())
    val state = session?.let { model.pulse(server).state(it, System.currentTimeMillis()) } ?: State.IDLE
    val operator = board?.operator != false

    LaunchedEffect(server, ref, resumed) {
        var n = 0
        while (resumed) {
            try {
                val api = model.api(server) ?: break
                val c = api.conversation(ref)
                if (!ref.running && c.pid != 0 && model.session(server, c.pid) != null) {   // it was reopened
                    model.replace(Screen.Chat(server, Ref(c.pid)))
                    break
                }
                model.convos[at] = c
                error = null
                // A message shows as pending until the transcript has it.
                pending.removeAll { p -> c.messages.any { it.role == "user" && it.text.trim() == p.text.trim() } }
            } catch (e: dev.openvibes.idlebeat.ApiException) {
                if (e.code != 404) error = e.message
                else if (!ref.running) error = "This conversation isn't on the server any more."
                else if (model.ended(server, ref)) break
                else gone = true
            }
            if (n++ % 3 == 0 || model.boards[server]?.jobs?.isNotEmpty() == true) { model.refresh(server); Feeds.poll(context, server, ref.pid) }
            delay(if (ref.running) 3000 else 10000)
        }
    }

    Column(Modifier.fillMaxSize().statusBarsPadding().imePadding()) {
        // ---- header
        Row(Modifier.fillMaxWidth().padding(end = 4.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = { model.back() }) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back") }
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Dot(C.of(agent))
                    Spacer(Modifier.width(8.dp))
                    Text(subject?.title?.ifEmpty { null } ?: agent.name,
                        fontWeight = FontWeight.SemiBold, fontSize = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                val sub = listOfNotNull(
                    agent.short.takeIf { subject?.title?.isNotEmpty() == true },
                    subject?.let { tilde(it.cwd, board?.home.orEmpty()) },
                    session?.tmux?.ifEmpty { null }?.let { "tmux $it" },
                ).joinToString(" · ")
                Text(sub, color = C.faint, fontSize = 12.sp, fontFamily = Mono, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (session != null) {
                Beat(state)
                Spacer(Modifier.width(6.dp))
                Text(stateLabel(state), fontSize = 13.sp, color = if (state == State.IDLE) C.muted else C.text)
            } else subject?.past?.let {
                Text("Ended " + ago(it.updated, System.currentTimeMillis() / 1000.0), fontSize = 13.sp, color = C.muted)
            }
            Box {
                IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "More") }
                DropdownMenu(menu, { menu = false }, containerColor = C.panel2) {
                    val close = { menu = false }
                    MenuItem("Continue in another agent", close) { model.sheet = Sheet.CarryOn(server, ref, other = true) }
                    MenuItem("Export as Markdown", close) {
                        scope.launch {
                            try {
                                val api = model.api(server) ?: return@launch
                                val link = api.export(ref)
                                val name = link.substringAfterLast('/').ifEmpty { "conversation.md" }
                                val file = java.net.URLDecoder.decode(name, "UTF-8")
                                val uri = Files.save(context, api.absolute(link), file, "text/markdown")
                                model.say("Saved to Downloads/Idlebeat")
                                Files.share(context, uri, "text/markdown", file)
                            } catch (e: Exception) { model.say(e.message ?: "Couldn't export") }
                        }
                    }
                    if (subject != null) MenuItem("Copy folder path", close) { copy(context, "Folder", subject.cwd); model.say("Folder path copied") }
                    if (session?.tmux?.isNotEmpty() == true) MenuItem("Copy attach command", close) {
                        copy(context, "Attach", "tmux attach -t ${session.tmux}"); model.say("Attach command copied")
                    }
                    if (session?.managed == true) MenuItem("Stop session", close, C.danger) { stopping = true }
                }
            }
        }
        // Servers before 0.6.0 know neither models nor how full the context is.
        if (operator && subject != null && !gone && board?.agents?.any { it.summarise } == true) Pills(subject,
            onModel = {
                if (session?.canSwitch == true) model.sheet = Sheet.SwitchModel(server, session.pid)
                else model.sheet = Sheet.CarryOn(server, ref, note = if (session == null) "" else
                    "Idlebeat didn't start this session, so it can't change its model while it runs. It can carry on in a new one, with any model.")
            },
            onContext = { model.sheet = Sheet.Compact(server, ref) },
        )

        // ---- tabs
        val subs = convo?.subagents.orEmpty()
        val running = subs.count { it.status == "running" }
        val tabs = buildList {
            add("Chat")
            if (session?.tmux?.isNotEmpty() == true) add("Terminal")
            if (subs.isNotEmpty()) add("Subagents " + if (running > 0) "$running/${subs.size}" else "${subs.size}")
        }
        val shown = if (tab < tabs.size) tab else 0   // the rest may still be loading
        if (tabs.size == 1) Box(Modifier.padding(top = 4.dp).fillMaxWidth().background(C.line).heightIn(1.dp, 1.dp))
        else TabRow(
            selectedTabIndex = shown, containerColor = C.bg, contentColor = C.text,
            indicator = { pos -> if (shown < pos.size) TabRowDefaults.SecondaryIndicator(Modifier.tabIndicatorOffset(pos[shown]), color = C.accent) },
            divider = { Box(Modifier.fillMaxWidth().background(C.line).heightIn(1.dp, 1.dp)) },
        ) {
            tabs.forEachIndexed { i, label ->
                Tab(shown == i, { tab = i }, text = { Text(label, color = if (shown == i) C.text else C.muted) })
            }
        }

        val open = tabs[shown]
        Box(Modifier.weight(1f)) {
            when {
                gone -> Notice("This session has ended", "Its process exited. If its conversation was saved, it's in the list of earlier sessions.")
                open == "Terminal" && session != null -> Terminal(model, server, session, resumed)
                open.startsWith("Subagents") -> Subagents(subs) { s -> model.open(Screen.Sub(server, ref, s.id, s.description.ifEmpty { s.type })) }
                else -> Messages(convo, agent, pending, error,
                    onContinue = { model.sheet = Sheet.CarryOn(server, ref, other = true) },
                    onSub = { id -> subs.firstOrNull { it.id == id }?.let { model.open(Screen.Sub(server, ref, it.id, it.description)) } })
            }
        }

        // ---- what can be done: type into it, or carry on from it
        if (!gone && !open.startsWith("Subagents")) {
            if (!ref.running) Earlier(subject, agent,
                onReopen = { model.sheet = Sheet.CarryOn(server, ref) },
                onOther = { model.sheet = Sheet.CarryOn(server, ref, other = true) })
            else Composer(session, agent, convo, onContinue = { model.sheet = Sheet.CarryOn(server, ref) }) { text ->
                pending += Message("user", text, System.currentTimeMillis() / 1000.0)
                scope.launch {
                    try { model.api(server)?.send(ref.pid, text) } catch (e: Exception) {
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
            text = { Text("This ends tmux session ${session.tmux}. Anything ${agent.name} was doing stops. You can reopen the conversation later.") },
            confirmButton = {
                TextButton(onClick = {
                    stopping = false
                    scope.launch {
                        try { model.api(server)?.stop(session.tmux); model.say("Stopped"); model.back(); model.refreshSoon(server) }
                        catch (e: Exception) { model.say(e.message ?: "Couldn't stop it") }
                    }
                }) { Text("Stop", color = C.danger) }
            },
            dismissButton = { TextButton(onClick = { stopping = false }) { Text("Cancel") } },
            containerColor = C.panel,
        )
    }
}

/** The model a session uses and how full its context is; tap either to change it. */
@Composable
private fun Pills(s: Subject, onModel: () -> Unit, onContext: () -> Unit) {
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 14.dp, vertical = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Pill(onModel) {
            Text(modelWords(s.modelName, s.effort).ifEmpty { "Model" }, fontSize = 13.5.sp, maxLines = 1)
            Icon(Icons.Rounded.KeyboardArrowDown, "Change model", tint = C.muted, modifier = Modifier.size(18.dp))
        }
        Pill(onContext) {
            if (s.context.used > 0) {
                Meter(s.context)
                Spacer(Modifier.width(10.dp))
            }
            Text("Compact", fontSize = 13.5.sp)
        }
    }
}

@Composable
private fun Pill(click: () -> Unit, content: @Composable () -> Unit) {
    Row(
        Modifier.clip(RoundedCornerShape(10.dp)).border(1.dp, C.line2, RoundedCornerShape(10.dp)).clickable(onClick = click)
            .heightIn(min = 40.dp).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) { content() }
}

/** Under an earlier session: what it can still do. */
@Composable
private fun Earlier(s: Subject?, agent: Agent, onReopen: () -> Unit, onOther: () -> Unit) {
    Column(Modifier.fillMaxWidth().background(C.bg).navigationBarsPadding().padding(horizontal = 12.dp, vertical = 10.dp)) {
        if (s?.why?.isNotEmpty() == true) Text(s.why, color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(start = 4.dp, end = 4.dp, bottom = 8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (s != null && Way.RESUME in waysTo(agent, s)) Button(
                onReopen, Modifier.weight(1f).heightIn(min = 52.dp), shape = RoundedCornerShape(12.dp), contentPadding = PaddingValues(horizontal = 10.dp),
                colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk),
            ) { Text("Reopen", fontWeight = FontWeight.SemiBold, fontSize = 15.sp) }
            OutlinedButton(onOther, Modifier.weight(1.4f).heightIn(min = 52.dp), shape = RoundedCornerShape(12.dp), contentPadding = PaddingValues(horizontal = 10.dp)) {
                Text("Continue in another agent", color = C.text, fontSize = 14.sp, maxLines = 1)
            }
        }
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
    convo: Conversation?, agent: Agent, pending: List<Message>, error: String?,
    onContinue: (() -> Unit)? = null, onSub: (String) -> Unit = {},
) {
    val items = remember(convo, pending.size) { chatItems(convo?.messages.orEmpty() + pending) }
    val list = rememberLazyListState()
    var stuck by remember { mutableStateOf(true) }   // follow new messages while the user is at the bottom
    val dragged by list.interactionSource.collectIsDraggedAsState()
    var byHand by remember { mutableStateOf(false) }
    LaunchedEffect(dragged, list.isScrollInProgress) {
        if (dragged) byHand = true
        else if (byHand && !list.isScrollInProgress) {
            byHand = false
            val last = list.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            stuck = last >= list.layoutInfo.totalItemsCount - 2
        }
    }
    LaunchedEffect(items) { if (stuck && items.isNotEmpty()) list.scrollToItem(items.size + 1) }
    // The keyboard, or a row above, takes room from the list: keep its end in view.
    LaunchedEffect(list) {
        snapshotFlow { list.layoutInfo.viewportSize.height }.collect { if (stuck) list.scrollToItem(maxOf(0, list.layoutInfo.totalItemsCount - 1)) }
    }
    val now = System.currentTimeMillis() / 1000.0
    LazyColumn(
        state = list, modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (convo?.limit?.isNotEmpty() == true) item(key = "limit") {
            Panel(Modifier.fillMaxWidth()) {
                Column(Modifier.background(C.danger.copy(alpha = .08f)).padding(14.dp)) {
                    Text("${agent.name} hit a limit: ${convo.limit}", color = C.danger, fontSize = 14.sp)
                    if (onContinue != null) TextButton(onClick = onContinue, contentPadding = PaddingValues(0.dp)) {
                        Text("Continue in another agent →", color = C.text, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }
        val about = when {
            convo == null -> ""
            agent.custom && convo.messages.any { it.role == "screen" } -> "Idlebeat can't read ${agent.name}'s own files, so this is what its terminal showed."
            convo.partial && !agent.custom && convo.messages.none { it.role == "agent" } ->
                "Only your prompts are shown: ${agent.name} hasn't saved its side of this session."
            convo.total > convo.messages.size -> "Showing the newest ${convo.messages.size} of ${convo.total} entries. Export has them all."
            else -> ""
        }
        if (about.isNotEmpty()) item(key = "about") { Text(about, color = C.faint, fontSize = 12.5.sp) }
        if (error != null) item(key = "err") { Text(error, color = C.danger, fontSize = 13.sp) }
        if (convo != null && items.isEmpty()) item(key = "none") {
            Text("Nothing said yet.", color = C.faint, fontSize = 14.sp, modifier = Modifier.padding(20.dp))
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
        "note" -> Note(m)
        "screen" -> Box(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(C.panel).border(1.dp, C.line, RoundedCornerShape(8.dp))
                .horizontalScroll(rememberScrollState()).padding(10.dp)
        ) { SelectionContainer { Text(m.text, fontFamily = Mono, fontSize = 11.5.sp, lineHeight = 15.sp, softWrap = false) } }
        else -> Markdown(m.text, modifier = Modifier.fillMaxWidth().padding(end = 12.dp))
    }
}

/** Something that happened to the session. A compaction opens to show the summary it left. */
@Composable
private fun Note(m: Message) {
    var open by remember { mutableStateOf(false) }
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).border(1.dp, C.line, RoundedCornerShape(8.dp))
            .clickable(enabled = m.summary.isNotEmpty()) { open = !open }.padding(10.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(m.text, color = if (m.kind == "limit" || m.kind == "error") C.danger else C.muted, fontSize = 13.sp, modifier = Modifier.weight(1f))
            if (m.summary.isNotEmpty()) Icon(if (open) Icons.Rounded.KeyboardArrowDown else Icons.AutoMirrored.Rounded.KeyboardArrowRight, if (open) "Hide" else "Show", tint = C.faint,
                modifier = Modifier.size(18.dp))
        }
        AnimatedVisibility(open) { Markdown(m.summary, C.muted, Modifier.padding(top = 8.dp)) }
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
            Icon(if (open) Icons.Rounded.KeyboardArrowDown else Icons.AutoMirrored.Rounded.KeyboardArrowRight, null, tint = C.faint, modifier = Modifier.size(18.dp))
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
private fun Composer(session: Session?, agent: Agent, convo: Conversation?, onContinue: () -> Unit, send: (String) -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    val canType = session?.tmux?.isNotEmpty() == true
    Column(Modifier.fillMaxWidth().background(C.bg).navigationBarsPadding().padding(horizontal = 12.dp, vertical = 8.dp)) {
        if (session == null) return@Column   // still loading, or just ended
        if (!canType) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("This session runs in ${session.where.ifEmpty { "the background" }}, so Idlebeat can't type into it.",
                    color = C.faint, fontSize = 13.sp, modifier = Modifier.weight(1f).padding(4.dp))
                OutlinedButton(onContinue, shape = RoundedCornerShape(10.dp)) { Text("Continue it", color = C.text) }
            }
            return@Column
        }
        Row(verticalAlignment = Alignment.Bottom) {
            OutlinedTextField(
                text, { text = it },
                placeholder = { Text("Message ${agent.name}…", color = C.faint) },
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
                        Text(if (s.status == "running") "Running" else if (s.status == "stalled") "No word for 30 min" else "Done", color = if (s.status == "running") C.accent else C.muted, fontSize = 13.sp)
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
            Text("To stop one, use \"Stop subagents\" in the chat: it asks the session to.",
                color = C.faint, fontSize = 12.5.sp, modifier = Modifier.padding(4.dp))
        }
    }
}

/** One subagent's own conversation, read-only. */
@Composable
fun SubScreen(model: AppModel, server: String, ref: Ref, id: String, title: String, resumed: Boolean) {
    var convo by remember { mutableStateOf<Conversation?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(id, resumed) {
        while (resumed) {
            try { convo = model.api(server)?.conversation(ref, id); error = null } catch (e: Exception) { error = e.message }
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
        Box(Modifier.weight(1f).navigationBarsPadding()) { Messages(convo, model.agent(server, convo?.provider.orEmpty()), emptyList(), error) }
    }
}
