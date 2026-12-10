package dev.openvibes.idlebeat.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.Agent
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.Offer
import dev.openvibes.idlebeat.Sheet
import dev.openvibes.idlebeat.Spec
import dev.openvibes.idlebeat.modelWords
import dev.openvibes.idlebeat.plural
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** The agents a server can run, and adding CLIs Idlebeat doesn't know. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AgentsScreen(model: AppModel, server: String) {
    val scope = rememberCoroutineScope()
    val catalog = model.catalogs[server]
    val agents = (catalog?.agents ?: model.boards[server]?.agents.orEmpty()).sortedByDescending { it.installed }
    var removing by remember { mutableStateOf<Agent?>(null) }
    LaunchedEffect(server) {
        model.loadCatalog(server, force = true)
        repeat(10) {
            if (model.catalogs[server]?.offers?.values?.any { it.asking } != true) return@LaunchedEffect
            delay(4000)
            model.loadCatalog(server, force = true)
        }
    }
    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) { Header(model, "Agents", "On ${model.serverName(server)}") }
            IconButton(onClick = {
                model.say("Asking every CLI for its models…")
                scope.launch { model.loadCatalog(server, refresh = true) }
            }) { Icon(Icons.Rounded.Refresh, "Ask again which models there are") }
        }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 10.dp, bottom = 40.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(agents, key = { it.id }) { a ->
                val offer = model.offer(server, a.id)
                Panel(Modifier.fillMaxWidth()) {
                    Row(Modifier.padding(start = 14.dp, end = 6.dp, top = 10.dp, bottom = 10.dp).alpha(if (a.installed) 1f else .55f),
                        verticalAlignment = Alignment.CenterVertically) {
                        Dot(C.of(a))
                        Spacer(Modifier.width(11.dp))
                        Column(Modifier.weight(1f)) {
                            Text(a.name, fontWeight = FontWeight.SemiBold, fontSize = 15.5.sp)
                            Text(line(a, offer), color = C.faint, fontSize = 13.sp)
                        }
                        if (a.installed) TextButton(onClick = { model.sheet = Sheet.NewSession(server, a.id) }) { Text("Start", color = C.text) }
                        if (a.custom) Box {
                            var open by remember { mutableStateOf(false) }
                            IconButton(onClick = { open = true }) { Icon(Icons.Rounded.MoreVert, "More about ${a.name}", tint = C.muted) }
                            DropdownMenu(open, { open = false }, containerColor = C.panel2) {
                                if (offer.spec != null && catalog?.canAdd == true) DropdownMenuItem({ Text("Edit") }, {
                                    open = false
                                    model.sheet = Sheet.EditAgent(server, offer.spec, a.id)
                                })
                                DropdownMenuItem({ Text("Remove", color = C.danger) }, { open = false; removing = a })
                            }
                        }
                    }
                }
            }
            item(key = "add") {
                Column(Modifier.padding(top = 14.dp, start = 4.dp).navigationBarsPadding()) {
                    Text("Add an agent CLI", fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
                    when {
                        catalog == null -> Text("Custom agents need Idlebeat 0.6 or newer on the server.", color = C.muted, fontSize = 14.sp)
                        !catalog.canAdd -> {
                            Text("Agents added here run commands on ${model.serverName(server)}, so allow it once there:", color = C.muted, fontSize = 14.sp,
                                modifier = Modifier.padding(top = 2.dp, bottom = 6.dp))
                            SelectionContainer {
                                Text("python3 ~/.local/share/idlebeat/server/manager.py custom-agents on", fontFamily = Mono, fontSize = 12.5.sp)
                            }
                        }
                        else -> {
                            Text("Any CLI that runs in a terminal. Idlebeat starts it, shows its terminal, types into it and hands its work over.",
                                color = C.muted, fontSize = 14.sp, modifier = Modifier.padding(top = 2.dp, bottom = 6.dp))
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                catalog.presets.forEach { p ->
                                    FilterChip(false, { model.sheet = Sheet.EditAgent(server, p) }, { Text(p["name"]) }, colors = chipColors())
                                }
                                FilterChip(false, { model.sheet = Sheet.EditAgent(server, Spec()) }, { Text("Something else") }, colors = chipColors())
                            }
                        }
                    }
                }
            }
        }
    }
    removing?.let { a ->
        AlertDialog(
            onDismissRequest = { removing = null },
            title = { Text("Remove ${a.name}?") },
            text = { Text("It leaves the list of agents. Nothing is uninstalled, and you can add it again.") },
            confirmButton = {
                TextButton(onClick = {
                    removing = null
                    scope.launch {
                        try {
                            model.api(server)?.deleteAgent(a.id)
                            model.say("${a.name} removed")
                            model.agentsChanged(server)
                        } catch (e: Exception) { model.say(e.message ?: "Couldn't remove it") }
                    }
                }) { Text("Remove", color = C.danger) }
            },
            dismissButton = { TextButton(onClick = { removing = null }) { Text("Cancel") } },
            containerColor = C.panel,
        )
    }
}

private fun line(a: Agent, offer: Offer): String {
    if (!a.installed) return "Not installed"
    val n = offer.models.size
    if (offer.asking && n == 0) return "Asking for its models…"
    val usual = modelWords(offer.models.firstOrNull { it.id == offer.model }?.name ?: offer.model, offer.effort)
    return listOf(
        if (n > 0) plural(n, "model", "models") else "",
        if (usual.isEmpty()) "" else "default $usual",
        if (a.custom) offer.spec?.get("command").orEmpty() else "",
    ).filter { it.isNotEmpty() }.joinToString(" · ").ifEmpty { a.vendor }
}

/** The form for a custom agent CLI. */
@Composable
fun EditAgent(model: AppModel, sheet: Sheet.EditAgent) {
    val server = sheet.server
    val values = remember { mutableStateMapOf<String, String>().apply { putAll(sheet.spec.fields) } }
    var more by remember { mutableStateOf(false) }
    val task = rememberTask()

    @Composable
    fun line(key: String, label: String, hint: String, placeholder: String = "", mono: Boolean = true) =
        Entry(label, hint, values[key].orEmpty(), placeholder, mono = mono) { values[key] = it; task.error = null }

    SheetFrame(
        if (sheet.editing.isNotEmpty()) "Edit ${sheet.spec["name"]}" else if (sheet.spec["name"].isNotEmpty()) "Add ${sheet.spec["name"]}" else "Add an agent CLI",
        "Any CLI that runs in a terminal.", task, "Save",
        enabled = values["name"].orEmpty().isNotBlank() && values["command"].orEmpty().isNotBlank(),
        go = {
            task.run {
                val saved = model.api(server)!!.saveAgent(Spec(values.mapValues { it.value.trim() }), sheet.editing)
                model.sheet = null
                model.say(saved.name + (if (sheet.editing.isNotEmpty()) " saved" else " added") +
                    if (saved.installed) "" else ". Its command isn't installed on ${model.serverName(server)} yet")
                model.agentsChanged(server)
            }
        },
    ) {
        line("name", "Name", "", "Qwen Code", mono = false)
        line("command", "Command", "", "qwen")
        line("models", "Models", "optional, separated by commas", "qwen3-coder-plus, qwen3-max")
        line("model_args", "How it takes a model", "optional", "--model {model}")
        if (!more) TextButton(onClick = { more = true }, contentPadding = PaddingValues(0.dp), modifier = Modifier.padding(top = 6.dp)) {
            Text("More options", color = C.muted)
        } else {
            line("efforts", "Effort levels", "separated by commas", "low, medium, high")
            line("effort_args", "How it takes an effort level", "", "--effort {effort}")
            line("prompt_args", "How it takes a first prompt", "empty: typed in", "-i {prompt}")
            line("compact", "Its compact command", "", "/compact")
            line("process", "Process name", "if it isn't the command's")
        }
    }
}
