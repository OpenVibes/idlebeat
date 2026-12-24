package dev.openvibes.idlebeat.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.LaptopMac
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.Agent
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.Computer
import dev.openvibes.idlebeat.Crew
import dev.openvibes.idlebeat.Dashboard
import dev.openvibes.idlebeat.Limit
import dev.openvibes.idlebeat.Node
import dev.openvibes.idlebeat.Ref
import dev.openvibes.idlebeat.Screen
import dev.openvibes.idlebeat.Sheet
import dev.openvibes.idlebeat.State
import dev.openvibes.idlebeat.Twig
import dev.openvibes.idlebeat.accountWords
import dev.openvibes.idlebeat.ago
import dev.openvibes.idlebeat.duration
import dev.openvibes.idlebeat.modelWords
import dev.openvibes.idlebeat.percent
import dev.openvibes.idlebeat.plural
import dev.openvibes.idlebeat.roleOf
import dev.openvibes.idlebeat.stateWords
import dev.openvibes.idlebeat.tilde
import dev.openvibes.idlebeat.title
import dev.openvibes.idlebeat.twigs
import dev.openvibes.idlebeat.until
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

private val STEP = 20.dp      // how far every level steps in
private val RAIL = 12.dp      // where a team's line runs, from the left edge of its boss's card
private val BEND = 25.dp      // the height at which a line reaches a card
private val GAP = 10.dp

/** Who works for whom, on every computer that reports to this server: as a chart, or as a list of cards. */
@Composable
fun Hierarchy(model: AppModel, server: String, board: Dashboard, now: Long) {
    val crew = model.crews[server]
    val scope = rememberCoroutineScope()
    var asList by remember { mutableStateOf(model.store.crewAsList) }
    val edge = Modifier.padding(horizontal = 16.dp)
    fun open(n: Node) { model.sheet = Sheet.Member(server, n.id) }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(top = 8.dp, bottom = 120.dp)) {
        item(key = "head") { Box(edge) { Headline(crew, board) } }
        val error = model.crewErrors[server]
        if (error != null) item(key = "error") { Box(edge) { Note(error) } }
        if (crew == null) return@LazyColumn
        item(key = "look") {
            Row(edge.fillMaxWidth().padding(bottom = 18.dp), verticalAlignment = Alignment.CenterVertically) {
                Look(asList) { asList = it; model.store.crewAsList = it }
                Spacer(Modifier.weight(1f))
                if (crew.nodes.any { it.over && !it.inside }) TextButton(onClick = { scope.launch { model.change(server) { it.crewForget() } } }) {
                    Text("Clear finished", color = C.muted, fontSize = 13.sp)
                }
            }
        }
        if (crew.nodes.isEmpty()) item(key = "empty") { Box(edge) { Note("No agents are running. Start one, and everyone it hands work to shows up below it.") } }
        val tops = crew.children("")
        val alone = tops.filter { crew.children(it.id).isEmpty() }
        if (asList) {
            for ((i, t) in twigs(crew, model.folded).withIndex()) {
                if (t.depth == 0 && t.node == alone.firstOrNull()) item(key = "alone") { Alone(if (i == 0) 4.dp else 16.dp) }
                else if (t.depth == 0 && i > 0 && t.node !in alone) item(key = "gap:" + t.node.id) { Spacer(Modifier.height(12.dp)) }
                item(key = "n:" + t.node.id) { Box(edge) { TwigRow(t, crew, board) { open(t.node) } } }
            }
        } else {
            for (t in tops - alone.toSet()) item(key = "t:" + t.id) {
                TeamChart(t, crew, board, model.folded, model.unfolded, { if (it in model.folded) model.folded -= it else model.unfolded += it }, ::open)
            }
            if (alone.isNotEmpty()) item(key = "loners") { Column { Alone(6.dp); Loners(alone, crew, board, ::open) } }
        }
        item(key = "space") { Spacer(Modifier.height(18.dp)) }
        items(crew.computers, key = { "c:" + it.id }) { Box(edge) { ComputerCard(it, crew, board, now) } }
        item(key = "source") {
            Row(edge.fillMaxWidth().padding(start = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(if (!crew.juice) "Limits as the CLIs last wrote them" else crew.juiceError.ifEmpty { "Limits from Juice" }, color = C.faint, fontSize = 12.5.sp, modifier = Modifier.weight(1f))
                TextButton(onClick = { model.sheet = Sheet.Juice(server) }) { Text(if (crew.juice) "Juice" else "Connect Juice", color = C.muted, fontSize = 13.sp) }
            }
        }
    }
}

@Composable
private fun Alone(above: Dp) = Text("Working alone", fontWeight = FontWeight.SemiBold, fontSize = 16.sp, modifier = Modifier.padding(start = 20.dp, top = above, bottom = 12.dp))

/** Chart or list. */
@Composable
private fun Look(asList: Boolean, pick: (Boolean) -> Unit) {
    Row(Modifier.clip(RoundedCornerShape(10.dp)).background(C.panel).border(1.dp, C.line2, RoundedCornerShape(10.dp)).padding(3.dp)) {
        for ((list, word) in listOf(false to "Chart", true to "List")) Text(
            word, color = if (list == asList) C.text else C.muted, fontSize = 13.5.sp, fontWeight = FontWeight.Medium,
            modifier = Modifier.clip(RoundedCornerShape(7.dp)).background(if (list == asList) C.line2 else C.panel).selectable(list == asList, role = Role.Tab) { pick(list) }
                .padding(horizontal = 14.dp, vertical = 8.dp),
        )
    }
}

@Composable
private fun Note(text: String) = Panel(Modifier.fillMaxWidth().padding(bottom = GAP)) { Text(text, color = C.muted, fontSize = 14.sp, modifier = Modifier.padding(14.dp)) }

@Composable
private fun Headline(crew: Crew?, board: Dashboard) {
    Column(Modifier.padding(start = 4.dp, top = 12.dp, bottom = 14.dp)) {
        Kicker(board.host.substringBefore('.'))
        val now = crew?.nodes.orEmpty().filter { !it.over && it.state != "offline" }
        val working = now.count { it.state == "working" }
        Text(
            buildAnnotatedString {
                withStyle(SpanStyle(color = C.accent)) { append(if (crew == null) "–" else "$working") }
                append(if (working == 1) " agent working" else " agents working")
            },
            style = MaterialTheme.typography.headlineMedium, modifier = Modifier.padding(top = 2.dp),
        )
        if (crew == null) return@Column
        val waiting = now.count { it.state == "waiting" }
        val dry = now.count { it.dry }
        val down = crew.nodes.count { it.state == "down" || it.state == "failed" }
        Text(
            buildAnnotatedString {
                append("${plural(now.size, "agent", "agents")} on ${plural(now.map { it.computer }.distinct().size, "computer", "computers")}")
                if (waiting > 0) { append(", "); withStyle(SpanStyle(color = C.waiting)) { append(if (waiting == 1) "1 needs you" else "$waiting need you") } }
                if (dry > 0) { append(", "); withStyle(SpanStyle(color = C.waiting)) { append("$dry out of limit") } }
                if (down > 0) { append(", "); withStyle(SpanStyle(color = C.danger)) { append("$down down") } }
                append(".")
            },
            color = C.muted, fontSize = 15.sp,
        )
    }
}

// ------------------------------------------------------------------ a limit, as a glass

@Composable
fun Glass(limit: Limit?, color: Color, height: Dp = 28.dp) {
    val left = limit?.left ?: 0.0
    val level by animateFloatAsState(if (left <= 0.5) 0f else maxOf(left, 6.0).toFloat() / 100f, tween(800), label = "level")
    val rim = when {
        limit == null -> C.faint
        left < 20 -> C.danger
        else -> Color(0xFF6A7280)
    }
    Canvas(Modifier.size(height * .75f, height).alpha(if (limit?.old == true) .6f else 1f)) {
        val stroke = 1.5.dp.toPx()
        val (w, h) = size.width - stroke to size.height - stroke
        val cup = Path().apply {
            moveTo(stroke / 2, stroke / 2); lineTo(stroke / 2 + w, stroke / 2); lineTo(stroke / 2 + w * .87f, h * .94f)
            quadraticTo(stroke / 2 + w * .86f, stroke / 2 + h, stroke / 2 + w * .78f, stroke / 2 + h); lineTo(stroke / 2 + w * .22f, stroke / 2 + h)
            quadraticTo(stroke / 2 + w * .14f, stroke / 2 + h, stroke / 2 + w * .13f, h * .94f); close()
        }
        clipPath(cup) { drawRect(color, Offset(0f, size.height * (1 - level)), Size(size.width, size.height * level)) }
        drawPath(cup, rim, style = Stroke(stroke, pathEffect = if (limit == null || left <= 0.5) PathEffect.dashPathEffect(floatArrayOf(2.5.dp.toPx(), 2.dp.toPx())) else null))
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun ComputerCard(c: Computer, crew: Crew, board: Dashboard, now: Long) {
    val here = crew.nodes.count { it.computer == c.id && !it.inside && !it.over }
    Panel(Modifier.fillMaxWidth().padding(bottom = GAP).alpha(if (c.online) 1f else .55f)) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(if (c.os == "mac") Icons.Outlined.LaptopMac else Icons.Outlined.Dns, null, tint = C.muted, modifier = Modifier.size(18.dp))
                Text(c.name, fontWeight = FontWeight.SemiBold, fontSize = 15.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = 9.dp).weight(1f))
                Text(if (c.online) plural(here, "agent", "agents") else "last seen " + ago(c.seen, now / 1000.0), color = C.faint, fontSize = 12.5.sp)
            }
            if (c.pots.isEmpty()) Text("No limits known here yet", color = C.faint, fontSize = 13.sp, modifier = Modifier.padding(top = 8.dp))
            else FlowRow(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                for (p in c.pots) Row(verticalAlignment = Alignment.CenterVertically) {
                    val a = board.agent(p.agent)
                    Glass(p.limit, C.of(a), 34.dp)
                    Column(Modifier.padding(start = 10.dp)) {
                        Text(p.limit?.let(::percent) ?: "?", fontWeight = FontWeight.Bold, fontSize = 16.sp, lineHeight = 19.sp)
                        Text(listOf(a.short, p.plan).filter { it.isNotEmpty() }.joinToString(" · "), color = C.muted, fontSize = 12.sp, lineHeight = 16.sp)
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ the tree

/** An agent's card, with the lines that lead to it from the boss above. */
@Composable
private fun TwigRow(t: Twig, crew: Crew, board: Dashboard, open: () -> Unit) {
    val n = t.node
    val wire = Color(0xFF3A414D)
    val bend = when { n.state == "working" -> C.accent; n.state == "waiting" -> C.waiting; n.state == "down" || n.state == "failed" -> C.danger; else -> wire }
    Box(
        Modifier.fillMaxWidth().drawBehind {
            val line = 1.5.dp.toPx()
            fun x(level: Int) = (STEP * level + RAIL).toPx()
            // The lines of teams further up that go on below this card.
            t.rails.forEachIndexed { i, on -> if (on) drawLine(wire, Offset(x(i), 0f), Offset(x(i), size.height), line) }
            if (t.depth > 0) {
                val at = x(t.depth - 1)
                val r = 9.dp.toPx()
                drawLine(wire, Offset(at, 0f), Offset(at, if (t.last) BEND.toPx() - r else size.height), line)
                val curve = Path().apply { moveTo(at, BEND.toPx() - r); quadraticTo(at, BEND.toPx(), at + r, BEND.toPx()); lineTo((STEP * t.depth).toPx(), BEND.toPx()) }
                drawPath(curve, bend, style = Stroke(line))
            }
            if (t.open) drawLine(wire, Offset(x(t.depth), size.height - GAP.toPx()), Offset(x(t.depth), size.height), line)
        }.padding(start = STEP * t.depth, bottom = GAP)
    ) { NodeCard(n, crew, board, open) }
}

@Composable
fun Status(n: Node) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        if (!n.over && n.state != "offline") {
            Beat(when { n.state == "working" -> State.WORKING; n.state == "waiting" || n.dry -> State.WAITING; else -> State.IDLE })
            Spacer(Modifier.width(6.dp))
        }
        Text(stateWords(n), fontSize = 13.sp, maxLines = 1,
            color = when { n.state == "down" || n.state == "failed" -> C.danger; n.state == "working" || n.state == "waiting" || n.dry -> C.text; else -> C.muted })
    }
}

@Composable
private fun NodeCard(n: Node, crew: Crew, board: Dashboard, open: () -> Unit) {
    val agent = board.agent(n.agent)
    val quiet = n.state in setOf("done", "ended", "offline")
    val edge = if (n.state == "down" || n.state == "failed") C.danger.copy(alpha = .55f) else C.line2
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(if (quiet || n.inside) C.bg else C.panel).border(1.dp, edge, RoundedCornerShape(12.dp))
            .clickable(onClick = open).padding(horizontal = 13.dp, vertical = 11.dp)
    ) {
        Row {
            Box(Modifier.padding(top = 7.dp).alpha(if (quiet) .5f else 1f)) { Dot(C.of(agent)) }
            Text(title(n), fontWeight = FontWeight.SemiBold, fontSize = 15.sp, lineHeight = 21.sp, color = if (quiet) C.muted else C.text, maxLines = 2,
                overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = 9.dp).weight(1f))
            Status(n)
        }
        Column(Modifier.padding(start = 18.dp)) {
            val role = roleOf(n, crew)
            Row(Modifier.padding(top = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                if (role.isNotEmpty() && !n.inside) { Tag(role); Spacer(Modifier.width(8.dp)) }
                Text(listOf(if (n.agent.isEmpty()) "" else agent.short, n.model, n.effort).filter { it.isNotEmpty() }.joinToString(" · ").ifEmpty { if (n.kept) "Model not told" else "Waiting for it to start" },
                    color = C.muted, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (n.inside) return@Column
            val line = n.note.ifEmpty { if (n.task == title(n)) "" else n.task }
            if (line.isNotEmpty()) Text(line, color = C.muted, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 3.dp))
            val computer = crew.computer(n.computer) ?: return@Column
            HorizontalDivider(Modifier.padding(top = 9.dp, bottom = 8.dp), color = C.line)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(listOf(computer.name, n.where).filter { it.isNotEmpty() }.joinToString(" · "), fontSize = 12.5.sp, lineHeight = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(accountWords(n), color = C.faint, fontSize = 12.5.sp, lineHeight = 17.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                n.limit?.let { Text(percent(it), color = C.muted, fontWeight = FontWeight.SemiBold, fontSize = 13.sp, modifier = Modifier.padding(horizontal = 9.dp)) }
                Glass(n.limit, C.of(agent))
            }
        }
    }
}

// ------------------------------------------------------------------ one agent

@Composable
private fun Fact(name: String, content: @Composable () -> Unit) {
    HorizontalDivider(color = C.line)
    Row(Modifier.fillMaxWidth().padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(name, color = C.faint, fontSize = 13.5.sp, modifier = Modifier.width(92.dp))
        Box(Modifier.weight(1f)) { content() }
    }
}

@Composable
private fun Fact(name: String, value: String) = Fact(name) { Text(value, fontSize = 14.5.sp) }

@Composable
fun Member(model: AppModel, sheet: Sheet.Member) {
    val server = sheet.server
    val board = model.boards[server] ?: return
    val crew = model.crews[server] ?: return
    val n = crew.node(sheet.id) ?: return
    val agent = board.agent(n.agent)
    val computer = crew.computer(n.computer)
    val session = if (n.local && n.pid != 0) model.session(server, n.pid) else null
    val task = rememberTask()
    val now = System.currentTimeMillis() / 1000.0
    val team = crew.below(n.id)
    SheetFrame(
        title(n), listOf(roleOf(n, crew), computer?.name.orEmpty()).filter { it.isNotEmpty() }.joinToString(" · "), task,
        if (session != null) "Open conversation" else "",
        go = { model.sheet = null; model.open(if (n.inside) Screen.Sub(server, Ref(n.pid), n.subagent, title(n)) else Screen.Chat(server, Ref(n.pid))) },
        below = {
            Row(Modifier.fillMaxWidth().padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                if (team.isNotEmpty()) Other(if (n.id in model.folded) "Unfold team" else "Fold team") {
                    model.folded = if (n.id in model.folded) model.folded - n.id else model.folded + n.id
                    model.sheet = null
                }
                if ((n.over || n.kept) && !n.inside) Other("Remove") { task.run { model.api(server)!!.crewForget(n.id); model.sheet = null; model.loadCrew(server) } }
            }
        },
    ) {
        Row(Modifier.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
            MarkTile(n, board, 44.dp)
            Spacer(Modifier.width(12.dp))
            Status(n)
        }
        for (words in listOf(n.task, n.note)) if (words.isNotEmpty() && words != title(n)) Text(words, fontSize = 15.sp, lineHeight = 21.sp, modifier = Modifier.padding(bottom = 10.dp))
        Fact("Agent", listOf(agent.name, modelWords(n.model, n.effort)).filter { it.isNotEmpty() }.joinToString(" · "))
        if (computer != null) {
            Fact("Computer", computer.name + if (computer.online) "" else ", offline")
            Fact("App", listOf(n.where.ifEmpty { if (n.kept) "Not told" else "Background process" }, n.tmux).filter { it.isNotEmpty() }.joinToString(" · "))
        }
        if (n.cwd.isNotEmpty()) Fact("Folder", if (n.local) tilde(n.cwd, board.home) else n.cwd)
        if (computer != null) Fact("Account", accountWords(n))
        Fact(if (n.ended > 0) "Ended" else "Started", if (n.ended > 0) ago(n.ended, now) else duration((now - n.started).toLong()) + " ago")
        if (n.kept && n.ended == 0.0) Fact("Last word", ago(n.heard, now))
        if (!n.inside) Fact("Reports to") { BossPick(model, server, crew, n, task) }
        if (team.isNotEmpty()) Fact("Team", "${plural(team.size, "agent", "agents")}, ${team.count { it.state == "working" }} working")
        if (computer != null) Limits(n, crew, agent, now)
    }
}

@Composable
private fun Other(text: String, run: () -> Unit) = OutlinedButton(run, shape = RoundedCornerShape(12.dp)) { Text(text, color = C.text) }

@Composable
private fun BossPick(model: AppModel, server: String, crew: Crew, n: Node, task: Task) {
    var open by remember { mutableStateOf(false) }
    val mine = crew.below(n.id).map { it.id }.toSet() + n.id
    Box {
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(9.dp)).border(1.dp, C.line2, RoundedCornerShape(9.dp)).clickable { open = true }.padding(start = 11.dp, end = 7.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(crew.node(n.boss)?.let(::title) ?: "Nobody", fontSize = 14.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            Icon(Icons.Outlined.ExpandMore, null, tint = C.faint, modifier = Modifier.size(20.dp))
        }
        DropdownMenu(open, { open = false }, containerColor = C.panel2) {
            fun choose(boss: String) = task.run { model.api(server)!!.crewMove(n.id, boss); model.loadCrew(server) }
            MenuItem("Nobody", { open = false }) { choose("") }
            for (k in crew.nodes) if (!k.inside && k.id !in mine) MenuItem(title(k).take(60) + " · " + crew.computer(k.computer)?.name.orEmpty(), { open = false }) { choose(k.id) }
        }
    }
}

@Composable
private fun ColumnScope.Limits(n: Node, crew: Crew, agent: Agent, now: Double) {
    Label("Usage limit")
    val limit = n.limit
    if (limit == null) {
        Text(
            if (n.accountId.isNotEmpty() && n.account.isEmpty()) "This session runs on another account than the one the CLI is signed in with, so its limit isn't known. Give the account its e-mail in the web app, and Idlebeat uses that account's limit from any computer that reports it."
            else if (crew.juice) "Juice doesn't report this account." else "Not known yet. ${agent.name} writes it down when it is used, or connect Juice for live limits.",
            color = C.muted, fontSize = 13.5.sp,
        )
        return
    }
    for (w in limit.windows) Column(Modifier.padding(bottom = 10.dp)) {
        Row {
            Text(w.title, color = C.muted, fontSize = 13.5.sp, modifier = Modifier.weight(1f))
            Text(listOf("${w.left.roundToInt()}% left", if (w.resetsAt > 0) "resets " + until(w.resetsAt, now) else "").filter { it.isNotEmpty() }.joinToString(" · "), fontSize = 13.5.sp)
        }
        Box(Modifier.padding(top = 5.dp).fillMaxWidth().height(8.dp).clip(RoundedCornerShape(4.dp)).background(C.line2)) {
            Box(Modifier.fillMaxHeight().fillMaxWidth((w.left / 100).toFloat().coerceIn(0f, 1f)).clip(RoundedCornerShape(4.dp)).background(if (w.left < 20) C.danger else C.of(agent)))
        }
    }
    Text((if (limit.juice) "From Juice" else if (limit.told) "Told by the agent" else "From the CLI's own files") + if (limit.at > 0) ", " + ago(limit.at, now) else "", color = C.faint, fontSize = 12.5.sp)
}

@Composable
fun JuiceSheet(model: AppModel, sheet: Sheet.Juice) {
    val crew = model.crews[sheet.server]
    var url by remember { mutableStateOf(crew?.juiceUrl.orEmpty()) }
    var key by remember { mutableStateOf("") }
    val task = rememberTask()
    SheetFrame(
        "Live limits from Juice", "Juice reads how much of each agent's usage limit is left, on every computer. Make a key with the scope \"read\" in its settings.", task, "Connect",
        enabled = url.isNotBlank() && key.isNotBlank(),
        go = { task.run { model.api(sheet.server)!!.crewJuice(url.trim(), key.trim()); model.sheet = null; model.say("Connected to Juice"); model.loadCrew(sheet.server) } },
        below = {
            if (crew?.juice == true) TextButton({ task.run { model.api(sheet.server)!!.crewJuice("", ""); model.sheet = null; model.loadCrew(sheet.server) } },
                Modifier.fillMaxWidth().padding(top = 6.dp)) { Text("Disconnect", color = C.danger) }
        },
    ) {
        Entry("Juice server", "", url, "http://100.x.y.z:8980", mono = true) { url = it; task.error = null }
        Entry("Key", "", key, "juk_…", mono = true) { key = it; task.error = null }
    }
}
