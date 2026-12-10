package dev.openvibes.idlebeat.ui

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.Block
import dev.openvibes.idlebeat.Span
import dev.openvibes.idlebeat.State
import dev.openvibes.idlebeat.blocks
import dev.openvibes.idlebeat.spans

@Composable
fun Dot(color: Color, size: Dp = 9.dp) {
    Box(Modifier.size(size).clip(RoundedCornerShape(3.dp)).background(color))
}

/** Three dots: they climb in turn while working, sit still when idle, and turn amber when the agent needs you. */
@Composable
fun Beat(state: State, modifier: Modifier = Modifier) {
    val t = rememberInfiniteTransition(label = "beat")
    val phase by t.animateFloat(0f, 3f, infiniteRepeatable(tween(900), RepeatMode.Restart), label = "phase")
    val color = when (state) {
        State.WORKING -> C.accent
        State.WAITING -> C.waiting
        State.IDLE -> C.faint
    }
    Canvas(modifier.size(20.dp, 10.dp)) {
        val r = 2.dp.toPx()
        val gap = 7.dp.toPx()
        for (i in 0..2) {
            // The working dot rises and falls smoothly: distance from the phase picks how high.
            val lift = if (state == State.WORKING) (1f - minOf(1f, kotlin.math.abs(phase - i - 0.5f) * 2f)).coerceAtLeast(0f) else 0f
            drawCircle(color, r, Offset(r + i * gap, size.height - r - lift * 4.dp.toPx()))
        }
    }
}

fun stateLabel(s: State) = when (s) {
    State.WORKING -> "Working"
    State.WAITING -> "Needs you"
    State.IDLE -> "Idle"
}

@Composable
fun Tag(text: String, color: Color = C.muted, border: Color = C.line2) {
    Text(
        text,
        color = color,
        fontSize = 11.5.sp,
        modifier = Modifier
            .border(1.dp, border, RoundedCornerShape(6.dp))
            .padding(horizontal = 7.dp, vertical = 1.dp)
    )
}

@Composable
fun Panel(modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    Box(
        modifier
            .clip(RoundedCornerShape(12.dp))
            .background(C.panel)
            .border(1.dp, C.line, RoundedCornerShape(12.dp))
    ) { content() }
}

@Composable
fun Kicker(text: String, modifier: Modifier = Modifier) {
    Text(text.uppercase(), style = MaterialTheme.typography.labelSmall, modifier = modifier)
}

fun inline(text: String, codeBg: Color = C.panel2): AnnotatedString = buildAnnotatedString {
    for ((kind, s) in spans(text)) {
        when (kind) {
            Span.PLAIN -> append(s)
            Span.BOLD -> withStyle(SpanStyle(fontWeight = FontWeight.SemiBold, color = C.text)) { append(s) }
            Span.ITALIC -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { append(s) }
            Span.CODE -> withStyle(SpanStyle(fontFamily = Mono, fontSize = 13.sp, background = codeBg, color = C.text)) { append(" $s ") }
        }
    }
}

/** An agent's reply: the Markdown subset from Logic.kt, selectable. */
@Composable
fun Markdown(text: String, color: Color = C.text, modifier: Modifier = Modifier) {
    SelectionContainer(modifier) {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            for (b in blocks(text)) when (b) {
                is Block.Para -> Text(inline(b.text), color = color, fontSize = 15.sp, lineHeight = 22.sp)
                is Block.Heading -> Text(inline(b.text), color = C.text, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
                is Block.Bullet -> Row {
                    Text(b.mark, color = C.faint, fontSize = 15.sp, modifier = Modifier.width(if (b.mark.length > 1) 24.dp else 16.dp))
                    Text(inline(b.text), color = color, fontSize = 15.sp, lineHeight = 22.sp)
                }
                is Block.Code -> Box(
                    Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(C.panel2)
                        .horizontalScroll(rememberScrollState()).padding(10.dp)
                ) { Text(b.text, fontFamily = Mono, fontSize = 12.5.sp, color = C.text, lineHeight = 18.sp) }
                is Block.Quote -> Row {
                    Box(Modifier.width(3.dp).size(3.dp, 20.dp).background(C.line2))
                    Spacer(Modifier.width(10.dp))
                    Text(inline(b.text), color = C.muted, fontSize = 15.sp)
                }
            }
        }
    }
}
