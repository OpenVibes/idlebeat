package dev.openvibes.idlebeat.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.RadioButton
import androidx.compose.material3.RadioButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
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
import dev.openvibes.idlebeat.Agent
import dev.openvibes.idlebeat.ApiException
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.Now
import dev.openvibes.idlebeat.Sheet
import dev.openvibes.idlebeat.State
import dev.openvibes.idlebeat.Way
import dev.openvibes.idlebeat.cleanFolder
import dev.openvibes.idlebeat.contextWords
import dev.openvibes.idlebeat.folderName
import dev.openvibes.idlebeat.tilde
import dev.openvibes.idlebeat.waysTo

/** The installed agents as cards, two to a row. */
@Composable
private fun AgentCards(agents: List<Agent>, selected: String, about: (Agent) -> String = { it.vendor }, pick: (String) -> Unit) {
    if (agents.isEmpty()) Text("No agent CLI was found on this server.", color = C.danger, fontSize = 14.sp)
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        agents.chunked(2).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                row.forEach { a ->
                    val on = selected == a.id
                    Column(
                        Modifier.weight(1f).clip(RoundedCornerShape(12.dp))
                            .background(if (on) C.of(a).copy(alpha = .1f) else C.bg)
                            .border(1.dp, if (on) C.of(a) else C.line2, RoundedCornerShape(12.dp))
                            .clickable { pick(a.id) }
                            .padding(12.dp)
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Dot(C.of(a))
                            Spacer(Modifier.width(8.dp))
                            Text(a.name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        Text(about(a), color = C.faint, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.padding(start = 17.dp))
                    }
                }
                if (row.size == 1) Spacer(Modifier.weight(1f))
            }
        }
    }
}

/** A folder on the server, with the ones used lately a tap away. */
@Composable
private fun Folder(model: AppModel, server: String, folder: String, change: (String) -> Unit) {
    val home = model.boards[server]?.home.orEmpty()
    val used = model.boards[server]?.sessions.orEmpty().map { it.cwd } + model.catalogs[server]?.folders.orEmpty()
    val recent = (model.store.folders(server) + used.map { tilde(it, home) } + "~/Desktop").distinct().take(8)
    Entry("Folder", "inside the server's home", folder, "~/Desktop", mono = true, change = change)
    Row(Modifier.padding(top = 4.dp).horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        recent.forEach { f -> FilterChip(f == folder, { change(f) }, { Text(folderName(f), fontSize = 12.5.sp) }, colors = chipColors()) }
    }
}

@Composable
fun NewSession(model: AppModel, sheet: Sheet.NewSession) {
    val server = sheet.server
    val agents = model.boards[server]?.installed.orEmpty()
    var chosen by remember { mutableStateOf(sheet.agent.ifEmpty { model.store.lastAgent }) }
    val agent = (agents.firstOrNull { it.id == chosen } ?: agents.firstOrNull())?.id.orEmpty()
    val picked = rememberPicked(model, server, agent)
    var folder by remember { mutableStateOf(model.store.folders(server).firstOrNull() ?: "~/Desktop") }
    var prompt by remember { mutableStateOf("") }
    val task = rememberTask()
    SheetFrame(
        "New session", "Starts the agent in a new tmux session on ${model.serverName(server)}.",
        task, "Start ${model.agent(server, agent).name}", enabled = agent.isNotEmpty(),
        go = {
            task.run {
                val cwd = cleanFolder(folder)
                val choice = picked.choice(model.offer(server, agent))
                val name = model.api(server)!!.start(agent, cwd, prompt.trim(), choice)
                model.store.lastAgent = agent
                model.store.useFolder(server, cwd)
                model.store.setUsual(server, agent, choice)
                model.sheet = null
                model.openWhenListed(server, name)
            }
        },
    ) {
        Label("Agent")
        if (model.boards[server] == null) Text("Connecting…", color = C.muted, fontSize = 14.sp) else AgentCards(agents, agent) { chosen = it }
        ModelPicker(model, server, picked)
        Folder(model, server, folder) { folder = it; task.error = null }
        Entry("First prompt", "optional", prompt, "What should it do?", lines = 4) { prompt = it }
    }
}

@Composable
fun CarryOn(model: AppModel, sheet: Sheet.CarryOn) {
    val server = sheet.server
    val board = model.boards[server]
    val task = rememberTask()
    val s = model.subject(server, sheet.ref)
    if (s == null || board == null) {
        SheetFrame("Continue", "That session has ended. It's in the list of earlier sessions.", task, "", {}) {}
        return
    }
    val agents = board.installed
    var agent by remember {
        val other = agents.firstOrNull { it.id != s.provider }?.id
        val own = agents.firstOrNull { it.id == s.provider }?.id
        mutableStateOf((if (sheet.other || s.limit) other ?: own else own ?: other).orEmpty())
    }
    val ways = if (agent.isEmpty()) emptyList() else waysTo(board.agent(agent), s)
    var way by remember(agent) { mutableStateOf(if (s.limit) Way.HANDOFF else ways.firstOrNull() ?: Way.HANDOFF) }
    val picked = rememberPicked(model, server, agent,
        start = if (agent == s.provider && s.model.isNotEmpty()) dev.openvibes.idlebeat.Choice(s.model, s.effort) else null, called = s.modelName)
    var folder by remember { mutableStateOf(if (s.why.isNotEmpty()) model.store.folders(server).firstOrNull() ?: "~/Desktop" else tilde(s.cwd, board.home)) }
    var note by remember { mutableStateOf("") }
    val name = board.agent(agent).name
    SheetFrame(
        "Continue this session",
        sheet.note.ifEmpty {
            s.title.ifEmpty { board.agent(s.provider).name + " session" } + " · " + tilde(s.cwd, board.home) + if (s.limit) " · it hit a usage limit" else ""
        },
        task, if (way == Way.RESUME) "Reopen session" else "Start session", enabled = agent.isNotEmpty(),
        go = {
            task.run {
                val choice = picked.choice(model.offer(server, agent))
                val tmux = model.api(server)!!.carryOn(s.ref, agent, way, note.trim(), cleanFolder(folder), choice)
                model.store.setUsual(server, agent, choice)
                model.sheet = null
                model.openWhenListed(server, tmux)
            }
        },
    ) {
        Label("Continue in")
        AgentCards(agents, agent, { if (it.id == s.provider) "This session's agent" else it.vendor }) { agent = it }
        Label("How")
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            ways.forEach { w ->
                val (title, text) = when (w) {
                    Way.RESUME -> "Reopen it" to "The same conversation, in $name."
                    Way.FORK -> "Fork it" to "A copy with everything said so far, in $name."
                    Way.HANDOFF -> "Hand it over" to "A new $name session that reads the whole conversation first."
                }
                Mode(title, text, way == w) { way = w }
            }
        }
        ModelPicker(model, server, picked)
        if (way == Way.HANDOFF) Folder(model, server, folder) { folder = it; task.error = null }
        Entry(if (way == Way.HANDOFF) "Anything to add" else "First message", "optional", note,
            if (way == Way.HANDOFF) "For example: the tests in api/ still fail" else "Leave it empty to pick up where it was", lines = 3) { note = it }
    }
}

@Composable
fun SwitchModel(model: AppModel, sheet: Sheet.SwitchModel) {
    val server = sheet.server
    val task = rememberTask()
    val s = model.session(server, sheet.pid)
    if (s == null) {
        SheetFrame("Change model", "That session has ended.", task, "", {}) {}
        return
    }
    // What it used when the sheet opened: the list refreshes underneath.
    val now = remember { Now(s.model, s.modelName, s.effort) }
    val picked = rememberPicked(model, server, s.provider, now)
    var busy by remember { mutableStateOf(false) }
    fun go(force: Boolean) = task.run {
        val choice = picked.choice(model.offer(server, s.provider))
        if (choice.model == null && choice.effort == null) { model.sheet = null; return@run }
        try {
            model.api(server)!!.switch(s.pid, choice, force)
        } catch (e: ApiException) {
            if (!e.message.orEmpty().contains("working right now", ignoreCase = true)) throw e
            busy = true
            error("It's working right now. Wait for it to finish, or switch anyway: that cuts it off.")
        }
        model.sheet = null
        model.say("Switched. The conversation carries on.")
        model.refreshSoon(server)
    }
    SheetFrame(
        "Change model", "${model.agent(server, s.provider).name} reopens with the same conversation. Its usual default stays as it is.",
        task, "Switch", go = { go(false) },
        below = {
            if (busy) TextButton(onClick = { go(true) }, modifier = Modifier.fillMaxWidth().padding(top = 4.dp), enabled = !task.busy) {
                Text("Switch anyway", color = C.danger)
            }
        },
    ) { ModelPicker(model, server, picked) }
}

@Composable
fun Compact(model: AppModel, sheet: Sheet.Compact) {
    val server = sheet.server
    val board = model.boards[server]
    val task = rememberTask()
    val s = model.subject(server, sheet.ref)
    if (s == null || board == null) {
        SheetFrame("Compact", "That session has ended. It's in the list of earlier sessions.", task, "", {}) {}
        return
    }
    val own = board.agent(s.provider)
    val canHere = s.session?.canCompact == true
    var here by remember { mutableStateOf(canHere) }
    val writers = board.installed.filter { it.summarise }
    var writer by remember { mutableStateOf((writers.firstOrNull { it.id == s.provider } ?: writers.firstOrNull())?.id.orEmpty()) }
    var reader by remember { mutableStateOf((board.installed.firstOrNull { it.id == s.provider } ?: board.installed.firstOrNull())?.id.orEmpty()) }
    val writing = rememberPicked(model, server, writer, start = dev.openvibes.idlebeat.Choice("", ""))
    val reading = rememberPicked(model, server, reader,
        start = if (reader == s.provider && s.model.isNotEmpty()) dev.openvibes.idlebeat.Choice(s.model, s.effort) else null, called = s.modelName)
    val idle = s.session != null && model.pulse(server).state(s.session, System.currentTimeMillis()) != State.WORKING
    var stop by remember { mutableStateOf(idle) }   // ending one in the middle of something should be a choice
    var note by remember { mutableStateOf("") }
    SheetFrame(
        "Compact", "", task, "Compact", enabled = if (here) canHere else writer.isNotEmpty() && reader.isNotEmpty(),
        go = {
            task.run {
                val api = model.api(server)!!
                if (here) {
                    api.compactHere(s.ref.pid, note.trim())
                    model.say("${own.name} is compacting its context")
                } else {
                    val job = api.compact(s.ref, writer, writing.choice(model.offer(server, writer)), reader, reading.choice(model.offer(server, reader)),
                        note.trim(), s.session?.managed == true && stop, if (s.why.isNotEmpty()) "~/Desktop" else "")
                    model.watchJob(server, job)
                    model.say("Compacting. This takes a minute or two; you can carry on meanwhile.")
                }
                model.sheet = null
                model.refreshSoon(server)
            }
        },
    ) {
        Row(Modifier.padding(top = 6.dp, bottom = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            Meter(s.context, width = 90.dp, words = "")
            Text(contextWords(s.context).ifEmpty { "Idlebeat can't tell how full its context is" }.let { if (s.context.used > 0) "$it in use" else it },
                color = C.muted, fontSize = 14.sp)
        }
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (s.session != null) Mode("In this session", when {
                canHere -> "${own.name}'s own compact command."
                s.session.tmux.isEmpty() -> "Only for sessions that run in tmux."
                else -> "${own.name} has no compact command that Idlebeat knows."
            }, here, canHere) { here = true }
            Mode("Into a new session", "Any agent writes a short brief of the work, and any agent carries on from it.", !here) { here = false }
        }
        if (!here) {
            Label("Who writes the brief")
            AgentChips(writers, writer, label = { it.name }) { writer = it }
            ModelPicker(model, server, writing)
            Label("Who carries on")
            AgentChips(board.installed, reader, label = { it.name }) { reader = it }
            ModelPicker(model, server, reading)
            if (s.session?.managed == true) Row(
                Modifier.fillMaxWidth().padding(top = 10.dp).clip(RoundedCornerShape(8.dp)).clickable { stop = !stop }, verticalAlignment = Alignment.CenterVertically,
            ) {
                Checkbox(stop, { stop = it }, colors = CheckboxDefaults.colors(checkedColor = C.accent, checkmarkColor = C.accentInk))
                Text("Stop this session when the new one starts", fontSize = 14.5.sp)
            }
        }
        if (!here || own.compactNotes) Entry("What to keep", "optional", note, "For example: the API decisions and the failing test", lines = 3) { note = it }
    }
}

/** One of a few ways to do something. */
@Composable
private fun Mode(title: String, text: String, on: Boolean, enabled: Boolean = true, pick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).border(1.dp, if (on) C.accent else C.line2, RoundedCornerShape(12.dp))
            .clickable(enabled = enabled, onClick = pick).padding(end = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(on, pick, enabled = enabled, colors = RadioButtonDefaults.colors(selectedColor = C.accent))
        Column(Modifier.padding(vertical = 10.dp)) {
            Text(title, fontWeight = FontWeight.SemiBold, color = if (enabled) C.text else C.faint)
            Text(text, color = C.faint, fontSize = 13.sp)
        }
    }
}
