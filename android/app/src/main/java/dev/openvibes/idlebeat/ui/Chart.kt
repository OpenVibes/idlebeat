package dev.openvibes.idlebeat.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.PathFillType
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.Crew
import dev.openvibes.idlebeat.Dashboard
import dev.openvibes.idlebeat.Node
import dev.openvibes.idlebeat.accountWords
import dev.openvibes.idlebeat.markOf
import dev.openvibes.idlebeat.percent
import dev.openvibes.idlebeat.seats
import dev.openvibes.idlebeat.stateWords
import dev.openvibes.idlebeat.title
import dev.openvibes.idlebeat.width
import kotlin.math.roundToInt

/* The hierarchy as a chart: every agent is the mark of the company behind its model, with its team below it. Tapping one shows the rest. */

private val DROP = 52.dp      // room for the lines between two rows
private class Wire(val from: Offset, val to: Offset, val state: String)

@Composable
private fun loop(millis: Int, mode: RepeatMode, on: Boolean): State<Float> =
    if (on) rememberInfiniteTransition(label = "loop").animateFloat(0f, 1f, infiniteRepeatable(tween(millis, easing = LinearEasing), mode), label = "loop")
    else remember { mutableFloatStateOf(0f) }

/** The mark of an agent's model maker on its tile. An agent added by hand gets its first letter. */
@Composable
fun MarkTile(n: Node, board: Dashboard, size: Dp) {
    val mark = markOf(n)
    val agent = board.agent(n.agent)
    val gone = n.state == "down" || n.state == "failed"
    val tile = if (gone) Color(0xFF1B1D22) else if (mark != null) Color(mark.tile) else C.of(agent)
    val ink = if (gone) C.muted else if (mark != null) Color(mark.ink) else C.bg
    Box(Modifier.size(size).clip(RoundedCornerShape(size * .27f)).background(tile), contentAlignment = Alignment.Center) {
        if (mark == null) Text(agent.name.take(1).uppercase(), color = ink, fontWeight = FontWeight.Bold, fontSize = (size.value * .42f).sp)
        else {
            val path = remember(mark) { PathParser().parsePathString(mark.path).toPath().apply { fillType = PathFillType.EvenOdd } }
            Canvas(Modifier.size(size * .58f)) { scale(this.size.width / 24f, Offset.Zero) { drawPath(path, ink) } }
        }
    }
}

private fun ring(n: Node) = when {
    n.dry || n.state == "waiting" -> C.waiting
    n.state == "working" -> C.accent
    n.state == "down" || n.state == "failed" -> C.danger
    else -> Color.Transparent
}

/** One agent: its mark, its name, and what it is doing. The ring is its state, the glass what is left of its limit. */
@Composable
fun Face(n: Node, crew: Crew, board: Dashboard, slot: Dp, open: () -> Unit) {
    val kids = crew.children(n.id).any { !it.inside }
    val size = when { n.inside -> 40.dp; kids && n.boss.isEmpty() -> 68.dp; kids -> 58.dp; else -> 50.dp }
    val quiet = n.state in setOf("done", "ended", "offline")
    val ring = ring(n)
    val breath by loop(1200, RepeatMode.Reverse, n.state == "working")
    Column(
        Modifier.width(slot).clip(RoundedCornerShape(14.dp)).clickable(onClick = open).semantics {
            contentDescription = listOf(title(n), stateWords(n), n.model, crew.computer(n.computer)?.name.orEmpty(), if (n.inside) "" else accountWords(n)).filter { it.isNotEmpty() }.joinToString(", ")
        }.padding(horizontal = 3.dp, vertical = 2.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Box(Modifier.size(size + 10.dp), contentAlignment = Alignment.Center) {
            Box(Modifier.fillMaxSize().graphicsLayer { alpha = 1f - .6f * breath }.border(2.dp, ring, RoundedCornerShape((size + 10.dp) * .3f)))
            Box(Modifier.alpha(if (quiet) .42f else 1f)) { MarkTile(n, board, size) }
            if (n.limit != null && !n.inside && !n.over) Box(
                Modifier.align(Alignment.BottomEnd).offset(7.dp, 4.dp).clip(RoundedCornerShape(8.dp)).background(C.bg).padding(horizontal = 4.dp, vertical = 3.dp)
            ) { Glass(n.limit, C.of(board.agent(n.agent)), 19.dp) }
        }
        Text(title(n), fontSize = if (n.inside) 12.sp else 13.sp, lineHeight = 16.5.sp, fontWeight = FontWeight.SemiBold, color = if (quiet) C.muted else C.text, maxLines = 2,
            overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 6.dp))
        Text(stateWords(n), fontSize = 12.sp, lineHeight = 15.sp, color = if (ring == Color.Transparent) C.faint else ring, maxLines = 1, modifier = Modifier.padding(top = 1.dp))
    }
}

/** Helpers that are folded away. */
@Composable
private fun More(count: Int, folded: Boolean, slot: Dp, show: () -> Unit) {
    Column(Modifier.width(slot).clip(RoundedCornerShape(14.dp)).clickable(onClick = show).padding(2.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.padding(5.dp).size(50.dp).clip(RoundedCornerShape(14.dp)).background(C.panel2).border(1.dp, C.line2, RoundedCornerShape(14.dp)), contentAlignment = Alignment.Center) {
            Text("+$count", color = C.muted, fontWeight = FontWeight.SemiBold, fontSize = 15.sp)
        }
        Text(if (folded) "Folded" else "Finished", color = C.muted, fontSize = 12.5.sp, modifier = Modifier.padding(top = 6.dp))
    }
}

/** A team, boss on top. A wide one closes up first, then scrolls sideways, starting at the boss. */
@Composable
fun TeamChart(top: Node, crew: Crew, board: Dashboard, folded: Set<String>, unfolded: Set<String>, show: (String) -> Unit, open: (Node) -> Unit) {
    val seats = remember(crew, top.id, folded, unfolded) { seats(crew, top, folded, unfolded) }
    val slots = width(seats)
    BoxWithConstraints(Modifier.fillMaxWidth().padding(bottom = 26.dp)) {
        val room = maxWidth
        val slot = (room / slots).coerceIn(92.dp, 116.dp)
        val start = with(LocalDensity.current) { (slot * seats[0].x - room / 2).coerceAtLeast(0.dp).roundToPx() }
        val scroll = rememberScrollState(start)
        var wires by remember { mutableStateOf(emptyList<Wire>()) }
        val step by loop(2400, RepeatMode.Restart, seats.any { it.node.state == "working" && it.depth > 0 })
        Box(Modifier.fillMaxWidth().horizontalScroll(scroll), contentAlignment = Alignment.TopCenter) {
            Layout(
                content = {
                    for (s in seats) if (s.more > 0) More(s.more, s.node.id in folded, slot) { show(s.node.id) } else Face(s.node, crew, board, slot) { open(s.node) }
                },
                modifier = Modifier.drawBehind {
                    for (w in wires) {
                        val color = when (w.state) { "working" -> C.accent.copy(alpha = .55f); "waiting" -> C.waiting; "down", "failed" -> C.danger; "done", "ended", "offline" -> C.line2; else -> Color(0xFF3A414D) }
                        val dashes = if (w.state == "down" || w.state == "failed") PathEffect.dashPathEffect(floatArrayOf(4.dp.toPx(), 5.dp.toPx())) else null
                        drawLine(color, w.from, w.to, 1.5.dp.toPx(), pathEffect = dashes)
                        if (w.state == "working") drawCircle(C.accent, 2.2.dp.toPx(), w.from + (w.to - w.from) * step)   // work on its way down
                    }
                },
            ) { faces, limits ->
                val wide = slot.roundToPx()
                val placed = faces.map { it.measure(Constraints.fixedWidth(wide)) }
                val rows = IntArray(seats.maxOf { it.depth } + 1)
                seats.forEachIndexed { i, s -> rows[s.depth] = maxOf(rows[s.depth], placed[i].height) }
                val tops = IntArray(rows.size)
                for (d in 1 until rows.size) tops[d] = tops[d - 1] + rows[d - 1] + DROP.roundToPx()
                fun x(i: Int) = seats[i].x * slot.toPx()
                wires = seats.indices.filter { seats[it].boss >= 0 }.map { i ->
                    val b = seats[i].boss
                    Wire(Offset(x(b), tops[seats[b].depth] + placed[b].height + 3.dp.toPx()), Offset(x(i), tops[seats[i].depth] - 3.dp.toPx()), if (seats[i].more > 0) "" else seats[i].node.state)
                }
                layout((slot.toPx() * slots).roundToInt().coerceAtLeast(limits.minWidth), tops.last() + rows.last()) {
                    placed.forEachIndexed { i, p -> p.place((x(i) - wide / 2f).roundToInt(), tops[seats[i].depth]) }
                }
            }
        }
    }
}

/** Agents without a team. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun Loners(nodes: List<Node>, crew: Crew, board: Dashboard, open: (Node) -> Unit) {
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        val slot = maxWidth / (maxWidth / 108.dp).toInt().coerceAtLeast(1)
        FlowRow(Modifier.fillMaxWidth()) { for (n in nodes) Box(Modifier.padding(bottom = 18.dp)) { Face(n, crew, board, slot) { open(n) } } }
    }
}
