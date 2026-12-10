package dev.openvibes.idlebeat.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.RadioButton
import androidx.compose.material3.RadioButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.AGENTS
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.Screen
import dev.openvibes.idlebeat.Sheet
import dev.openvibes.idlebeat.agentName
import dev.openvibes.idlebeat.cleanFolder
import dev.openvibes.idlebeat.folderName
import dev.openvibes.idlebeat.tilde
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Sheets(model: AppModel) {
    val sheet = model.sheet ?: return
    ModalBottomSheet(
        onDismissRequest = { model.sheet = null },
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = C.panel,
        contentColor = C.text,
    ) {
        Column(
            Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).imePadding().navigationBarsPadding()
                .padding(start = 20.dp, end = 20.dp, bottom = 16.dp)
        ) {
            when (sheet) {
                is Sheet.AddServer -> AddServer(model, sheet)
                is Sheet.NewSession -> NewSession(model, sheet.server)
                is Sheet.Handoff -> Handoff(model, sheet.server, sheet.pid)
            }
        }
    }
}

@Composable
fun field() = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = C.line2, focusedBorderColor = C.accent.copy(alpha = .7f))

@Composable
private fun Title(title: String, text: String) {
    Text(title, fontWeight = FontWeight.Bold, fontSize = 22.sp)
    Text(text, color = C.muted, fontSize = 14.sp, modifier = Modifier.padding(top = 4.dp, bottom = 16.dp))
}

@Composable
private fun Label(text: String, hint: String = "") {
    Row(Modifier.padding(top = 14.dp, bottom = 6.dp)) {
        Text(text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
        if (hint.isNotEmpty()) Text("  $hint", color = C.faint, fontSize = 13.sp)
    }
}

@Composable
private fun Primary(text: String, busy: Boolean, enabled: Boolean = true, onClick: () -> Unit) {
    Button(
        onClick = onClick, enabled = enabled && !busy,
        modifier = Modifier.fillMaxWidth().padding(top = 20.dp).heightIn(min = 52.dp),
        shape = RoundedCornerShape(12.dp),
        colors = ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk,
            disabledContainerColor = C.accent.copy(alpha = .35f), disabledContentColor = C.accentInk),
    ) { Text(if (busy) "Working…" else text, fontWeight = FontWeight.SemiBold, fontSize = 16.sp) }
}

@Composable
private fun AddServer(model: AppModel, sheet: Sheet.AddServer) {
    val p = sheet.pairing
    val e = sheet.edit
    var name by remember { mutableStateOf(p?.name ?: e?.name.orEmpty()) }
    var address by remember { mutableStateOf(p?.server ?: e?.url.orEmpty()) }
    var key by remember { mutableStateOf(p?.key.orEmpty()) }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    Title(
        if (e != null) "Edit server" else "Add a server",
        if (p != null) "From a pairing link. Check the address, then save." else
            "A machine running the Idlebeat service. Its installer printed the address and an account key.",
    )
    Label("Address", "its Tailscale IP")
    OutlinedTextField(address, { address = it; error = null }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        placeholder = { Text(if (model.anyHost) "100.101.102.103 or 10.0.2.2:8841" else "100.101.102.103") },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next), colors = field(),
        shape = RoundedCornerShape(12.dp))
    Label("Name", "optional")
    OutlinedTextField(name, { name = it }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        placeholder = { Text("Uses the server's host name") }, colors = field(), shape = RoundedCornerShape(12.dp))
    Label("Account key", if (e != null) "leave empty to keep the saved one" else "")
    OutlinedTextField(key, { key = it; error = null }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        visualTransformation = PasswordVisualTransformation(), colors = field(), shape = RoundedCornerShape(12.dp),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done))
    Text("Saved encrypted on this phone. Operator keys can open chats and start sessions; viewer keys only see the list.",
        color = C.faint, fontSize = 12.5.sp, modifier = Modifier.padding(top = 8.dp))
    error?.let { Text(it, color = C.danger, fontSize = 14.sp, modifier = Modifier.padding(top = 12.dp)) }
    Primary(if (e != null) "Save" else "Connect", busy) {
        busy = true
        scope.launch {
            error = model.addServer(name, address, key, e)
            busy = false
            if (error == null) model.sheet = null
        }
    }
    if (e != null) TextButton(onClick = { model.sheet = null; model.removeServer(e.id) }, modifier = Modifier.fillMaxWidth().padding(top = 6.dp)) {
        Text("Remove this server", color = C.danger)
    }
}

@Composable
private fun AgentPicker(tools: List<String>, selected: String, sameAs: String = "", pick: (String) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        AGENTS.keys.chunked(2).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                row.forEach { key ->
                    val on = selected == key
                    val ok = tools.isEmpty() || key in tools
                    Column(
                        Modifier.weight(1f).clip(RoundedCornerShape(12.dp))
                            .background(if (on) C.agent(key).copy(alpha = .1f) else C.bg)
                            .border(1.dp, if (on) C.agent(key) else C.line2, RoundedCornerShape(12.dp))
                            .clickable(enabled = ok) { pick(key) }
                            .padding(12.dp)
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Dot(C.agent(key))
                            Spacer(Modifier.width(8.dp))
                            Text(AGENTS[key]!!.name, fontWeight = FontWeight.SemiBold, color = if (ok) C.text else C.faint)
                        }
                        Text(if (!ok) "Not installed" else if (key == sameAs) "Same CLI" else AGENTS[key]!!.blurb,
                            color = C.faint, fontSize = 12.5.sp, modifier = Modifier.padding(start = 17.dp))
                    }
                }
            }
        }
    }
}

@Composable
private fun NewSession(model: AppModel, server: String) {
    val board = model.boards[server]
    val tools = board?.tools.orEmpty()
    var agent by remember { mutableStateOf(model.store.lastAgent.takeIf { tools.isEmpty() || it in tools } ?: tools.firstOrNull() ?: "claude") }
    val recent = model.store.folders(server)
    var folder by remember { mutableStateOf(recent.firstOrNull() ?: "~/Desktop") }
    var prompt by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    Title("New session", "Starts the agent in a new tmux session on ${model.serverName(server)}. You can attach to it from any terminal.")
    Label("Agent")
    AgentPicker(tools, agent) { agent = it }
    Label("Folder", "inside the server's home")
    OutlinedTextField(folder, { folder = it; error = null }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        textStyle = androidx.compose.ui.text.TextStyle(fontFamily = Mono, fontSize = 14.sp, color = C.text),
        colors = field(), shape = RoundedCornerShape(12.dp))
    if (recent.isNotEmpty()) Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        recent.take(3).forEach { f ->
            FilterChip(f == folder, { folder = f }, { Text(folderName(f), fontSize = 12.5.sp) }, colors = chipColors())
        }
    }
    Label("First prompt", "optional")
    OutlinedTextField(prompt, { prompt = it }, modifier = Modifier.fillMaxWidth().heightIn(min = 110.dp),
        placeholder = { Text("What should it do?") }, colors = field(), shape = RoundedCornerShape(12.dp))
    error?.let { Text(it, color = C.danger, fontSize = 14.sp, modifier = Modifier.padding(top = 12.dp)) }
    Primary("Start ${agentName(agent)}", busy) {
        busy = true
        scope.launch {
            try {
                val cwd = cleanFolder(folder)
                val name = model.api(server)!!.start(agent, cwd, prompt.trim())
                model.store.lastAgent = agent
                model.store.useFolder(server, cwd)
                model.sheet = null
                model.openWhenListed(server, name)
            } catch (e: Exception) {
                error = e.message
            }
            busy = false
        }
    }
}

@Composable
private fun Handoff(model: AppModel, server: String, pid: Int) {
    val board = model.boards[server]
    val session = board?.sessions?.firstOrNull { it.pid == pid }
    if (session == null) {
        Title("Continue elsewhere", "That session has ended.")
        return
    }
    val canFork = session.provider in listOf("claude", "codex")
    var agent by remember { mutableStateOf(if (canFork) session.provider else "claude") }
    var mode by remember { mutableStateOf(if (canFork) "fork" else "handoff") }
    var note by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    val forkable = canFork && agent == session.provider
    if (!forkable && mode == "fork") mode = "handoff"
    Title("Continue elsewhere",
        "Starts a new tmux session in ${tilde(session.cwd, board.home)} that picks up where this ${agentName(session.provider)} session is.")
    Label("Continue in")
    AgentPicker(board.tools, agent, sameAs = session.provider) { agent = it }
    Label("Context")
    Mode("Fork with the full conversation", "Only for Claude Code or Codex, continuing in the same CLI.", mode == "fork", forkable) { mode = "fork" }
    Spacer(Modifier.height(8.dp))
    Mode("Hand over the conversation",
        "Idlebeat writes it to .idlebeat/ in the project (git-ignored) and the new agent reads it first.", mode == "handoff", true) { mode = "handoff" }
    Label("Anything to add", "optional")
    OutlinedTextField(note, { note = it }, modifier = Modifier.fillMaxWidth().heightIn(min = 90.dp),
        placeholder = { Text("For example: the tests in api/ still fail") }, colors = field(), shape = RoundedCornerShape(12.dp))
    error?.let { Text(it, color = C.danger, fontSize = 14.sp, modifier = Modifier.padding(top = 12.dp)) }
    Primary("Start session", busy) {
        busy = true
        scope.launch {
            try {
                val name = model.api(server)!!.handoff(pid, agent, mode, note.trim())
                model.sheet = null
                model.openWhenListed(server, name)
            } catch (e: Exception) {
                error = e.message
            }
            busy = false
        }
    }
}

@Composable
private fun Mode(title: String, text: String, on: Boolean, enabled: Boolean, pick: () -> Unit) {
    val border: Color = if (on) C.accent else C.line2
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).border(1.dp, border, RoundedCornerShape(12.dp))
            .clickable(enabled = enabled, onClick = pick).padding(12.dp),
        verticalAlignment = Alignment.Top,
    ) {
        RadioButton(on, pick, enabled = enabled, colors = RadioButtonDefaults.colors(selectedColor = C.accent))
        Column(Modifier.padding(top = 10.dp)) {
            Text(title, fontWeight = FontWeight.SemiBold, color = if (enabled) C.text else C.faint)
            Text(text, color = C.faint, fontSize = 13.sp)
        }
    }
}
