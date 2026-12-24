package dev.openvibes.idlebeat.ui

import android.Manifest
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.openvibes.idlebeat.AppModel
import dev.openvibes.idlebeat.BuildConfig
import dev.openvibes.idlebeat.CH_DOWN
import dev.openvibes.idlebeat.CH_FILES
import dev.openvibes.idlebeat.CH_FINISHED
import dev.openvibes.idlebeat.CH_LIMIT
import dev.openvibes.idlebeat.CH_SESSIONS
import dev.openvibes.idlebeat.CH_WAITING
import dev.openvibes.idlebeat.Files
import dev.openvibes.idlebeat.InboxItem
import dev.openvibes.idlebeat.LiveWatchService
import dev.openvibes.idlebeat.Notify
import dev.openvibes.idlebeat.PollWorker
import dev.openvibes.idlebeat.Screen
import dev.openvibes.idlebeat.Sheet
import dev.openvibes.idlebeat.State
import dev.openvibes.idlebeat.ago
import dev.openvibes.idlebeat.bytes
import dev.openvibes.idlebeat.tilde
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
fun Header(model: AppModel, title: String, sub: String = "") {
    Row(Modifier.fillMaxWidth().padding(end = 12.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = { model.back() }) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back") }
        Column {
            Text(title, fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
            if (sub.isNotEmpty()) Text(sub, color = C.faint, fontSize = 12.5.sp)
        }
    }
}

// ------------------------------------------------------------------ inbox

@Composable
fun InboxScreen(model: AppModel, server: String, resumed: Boolean) {
    var items by remember { mutableStateOf<List<InboxItem>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var deleting by remember { mutableStateOf<InboxItem?>(null) }
    val thumbs = remember { mutableStateMapOf<String, Bitmap>() }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val api = model.api(server)
    LaunchedEffect(server, resumed) {
        var first = true
        while (resumed && api != null) {
            try {
                val list = api.inbox()
                items = list
                error = null
                if (first && list.any { !it.seen }) { api.seen(); first = false; model.refresh(server) }
                for (i in list) if (i.mime.startsWith("image/") && i.id !in thumbs) Files.thumbnail(api.absolute(i.url))?.let { thumbs[i.id] = it }
            } catch (e: Exception) { error = e.message }
            delay(10000)
        }
    }
    Column(Modifier.fillMaxSize().statusBarsPadding()) {
        Header(model, "From your agents", "Files and notes sent with Idlebeat's MCP tools")
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            error?.let { e -> item { Text(e, color = C.danger) } }
            if (items?.isEmpty() == true) item {
                Notice("Nothing yet",
                    "Ask an agent for a file (\"Request a file\" in a chat) and it arrives here. On the server, `manager.py mcp-setup` connects the CLIs once.")
            }
            items(items.orEmpty(), key = { it.id }) { item ->
                Panel(Modifier.fillMaxWidth()) {
                    Row(Modifier.padding(12.dp)) {
                        Box(Modifier.size(52.dp).clip(RoundedCornerShape(10.dp)).background(C.panel2), contentAlignment = Alignment.Center) {
                            val bmp = thumbs[item.id]
                            if (bmp != null) Image(bmp.asImageBitmap(), null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
                            else Text(if (item.kind == "note") "✉" else item.name.substringAfterLast('.', "").uppercase().take(4).ifEmpty { "FILE" },
                                fontFamily = Mono, fontSize = 11.sp, color = C.muted)
                        }
                        Spacer(Modifier.width(12.dp))
                        Column(Modifier.weight(1f)) {
                            if (item.kind == "file") Text(item.name, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                            if (item.note.isNotEmpty()) Text(item.note, color = if (item.kind == "note") C.text else C.muted, fontSize = 14.sp)
                            val meta = listOfNotNull(
                                if (item.kind == "file") bytes(item.size) else null,
                                item.source.ifEmpty { null }?.let { tilde(it, model.boards[server]?.home.orEmpty()) },
                                "from ${item.sender}",
                                ago(item.created, System.currentTimeMillis() / 1000.0),
                            ).joinToString(" · ")
                            Text(meta, color = C.faint, fontSize = 12.sp, modifier = Modifier.padding(top = 2.dp))
                            Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                if (item.kind == "file" && api != null) {
                                    OutlinedButton(onClick = {
                                        scope.launch {
                                            try {
                                                // Links expire after 15 minutes: ask for a fresh list first.
                                                val fresh = api.inbox().firstOrNull { it.id == item.id } ?: item
                                                val uri = Files.save(context, api.absolute(fresh.url), item.name, item.mime)
                                                model.say("Saved to Downloads/Idlebeat")
                                                if (!Files.view(context, uri, item.mime)) Files.share(context, uri, item.mime, item.name)
                                            } catch (e: Exception) { model.say(e.message ?: "Couldn't download") }
                                        }
                                    }, shape = RoundedCornerShape(10.dp)) { Text("Open", color = C.text) }
                                }
                                TextButton(onClick = { deleting = item }) { Text("Delete", color = C.muted) }
                            }
                        }
                    }
                }
            }
        }
    }
    deleting?.let { item ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            title = { Text("Delete from the inbox?") },
            text = { Text(if (item.kind == "file") "${item.name} is removed from the server. Copies in Downloads stay." else "The note is removed from the server.") },
            confirmButton = {
                TextButton(onClick = {
                    deleting = null
                    scope.launch {
                        try { api?.delete(item.id); items = items?.filterNot { it.id == item.id } }
                        catch (e: Exception) { model.say(e.message ?: "Couldn't delete") }
                    }
                }) { Text("Delete", color = C.danger) }
            },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text("Cancel") } },
            containerColor = C.panel,
        )
    }
}

// ------------------------------------------------------------------ servers

@Composable
fun ServersScreen(model: AppModel, resumed: Boolean) {
    LaunchedEffect(resumed, model.servers) {
        while (resumed) {
            model.servers.forEach { model.refresh(it.id) }
            delay(10000)
        }
    }
    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().statusBarsPadding()) {
            Row(Modifier.fillMaxWidth().padding(start = 20.dp, end = 4.dp, top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Kicker("Idlebeat")
                    Text("Your machines", fontWeight = FontWeight.Bold, fontSize = 28.sp)
                }
                IconButton(onClick = { model.open(Screen.Settings) }) { Icon(Icons.Outlined.Settings, "Settings") }
            }
            if (model.servers.isEmpty()) Welcome(model)
            LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                items(model.servers, key = { it.id }) { s ->
                    val d = model.boards[s.id]
                    val err = model.errors[s.id]
                    val pulse = model.pulse(s.id)
                    val now = System.currentTimeMillis()
                    val states = d?.sessions?.map { pulse.state(it, now) }.orEmpty()
                    Panel(Modifier.fillMaxWidth().clickable { model.open(Screen.Board(s.id)) }) {
                        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(10.dp).clip(RoundedCornerShape(5.dp)).background(if (err != null) C.danger else if (d != null) C.accent else C.faint))
                            Spacer(Modifier.width(12.dp))
                            Column(Modifier.weight(1f)) {
                                Text(s.name, fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
                                Text(
                                    when {
                                        err != null -> err
                                        d == null -> "Connecting…"
                                        d.sessions.isEmpty() -> "No agents running"
                                        else -> "${d.sessions.size} agents · ${states.count { it == State.WORKING }} working" +
                                            states.count { it == State.WAITING }.let { if (it > 0) " · $it need you" else "" } +
                                            if (d.unseen > 0) " · ${d.unseen} new files" else ""
                                    },
                                    color = if (err != null) C.danger else C.muted, fontSize = 13.5.sp, maxLines = 2, overflow = TextOverflow.Ellipsis,
                                )
                                Text(s.url.removePrefix("http://").trimEnd('/'), color = C.faint, fontSize = 12.sp, fontFamily = Mono)
                            }
                            IconButton(onClick = { model.sheet = Sheet.AddServer(edit = s) }) { Icon(Icons.Outlined.Edit, "Edit", tint = C.muted) }
                        }
                    }
                }
            }
        }
        if (model.servers.isNotEmpty()) ExtendedFloatingActionButton(
            onClick = { model.sheet = Sheet.AddServer() },
            icon = { Icon(Icons.Rounded.Add, null) }, text = { Text("Add server") },
            containerColor = C.panel2, contentColor = C.text,
            modifier = Modifier.align(Alignment.BottomEnd).navigationBarsPadding().padding(20.dp),
        )
    }
}

@Composable
private fun Welcome(model: AppModel) {
    Column(Modifier.padding(20.dp)) {
        Text("Every coding agent on your machines: Claude Code, Codex, Gemini, Antigravity, OpenCode or your own. See what is running and how full its " +
            "context is, talk to it, pick up where an older session left off, and hear when one finishes or needs you.", color = C.muted, fontSize = 15.sp)
        Spacer(Modifier.heightIn(16.dp))
        Panel(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("1. Install the service on a Linux machine in your tailnet", fontWeight = FontWeight.SemiBold)
                Text("IDLEBEAT_HOST=my-server ./install-on-server.command", fontFamily = Mono, fontSize = 12.5.sp, color = C.muted)
                Text("2. Add it here with the address and key it prints", fontWeight = FontWeight.SemiBold)
                Text("Or open a pairing link from `manager.py account phone --role operator --link`.", color = C.muted, fontSize = 13.5.sp)
            }
        }
        androidx.compose.material3.Button(
            onClick = { model.sheet = Sheet.AddServer() },
            modifier = Modifier.fillMaxWidth().padding(top = 18.dp).heightIn(min = 52.dp),
            shape = RoundedCornerShape(12.dp),
            colors = androidx.compose.material3.ButtonDefaults.buttonColors(containerColor = C.accent, contentColor = C.accentInk),
        ) { Text("Add a server", fontWeight = FontWeight.SemiBold, fontSize = 16.sp) }
    }
}

// ------------------------------------------------------------------ settings

@Composable
fun SettingsScreen(model: AppModel) {
    val context = LocalContext.current
    val store = model.store
    var tick by remember { mutableStateOf(0) }   // re-read settings after a change
    var allowed by remember { mutableStateOf(Notify.allowed(context)) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { allowed = Notify.allowed(context) }
    Column(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding()) {
        Header(model, "Settings")
        Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp)) {
            key(tick) {
                Section("Notifications")
                if (!allowed) Panel(Modifier.fillMaxWidth().padding(bottom = 10.dp)) {
                    Column(Modifier.padding(14.dp)) {
                        Text("Notifications are off for Idlebeat", fontWeight = FontWeight.SemiBold)
                        Text("Turn them on to hear when an agent finishes or needs you.", color = C.muted, fontSize = 13.5.sp)
                        TextButton(onClick = {
                            if (Build.VERSION.SDK_INT >= 33) ask.launch(Manifest.permission.POST_NOTIFICATIONS)
                            else context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                                .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName))
                        }, contentPadding = PaddingValues(0.dp)) { Text("Turn on", color = C.accent) }
                    }
                }
                Toggle("Agent finished", "A session finished its turn and waits for you. Reply right from the notification.",
                    store.notify(CH_FINISHED)) { store.setNotify(CH_FINISHED, it); tick++ }
                Toggle("Agent needs you", "Claude Code asks for permission or an answer.", store.notify(CH_WAITING)) { store.setNotify(CH_WAITING, it); tick++ }
                Toggle("Usage limits", "A session stopped at its limit, with a shortcut to continue it in another agent.",
                    store.notify(CH_LIMIT)) { store.setNotify(CH_LIMIT, it); tick++ }
                Toggle("Agent went down", "An agent of the hierarchy stopped before its work was done.", store.notify(CH_DOWN)) { store.setNotify(CH_DOWN, it); tick++ }
                Toggle("Files and notes", "Something your agents sent you.", store.notify(CH_FILES)) { store.setNotify(CH_FILES, it); tick++ }
                Toggle("Sessions started and ended", "Every agent that starts or exits. Quiet notifications.",
                    store.notify(CH_SESSIONS)) { store.setNotify(CH_SESSIONS, it); tick++ }

                Section("How quickly")
                Toggle("Live watch", "Checks every 15 seconds while on, with a small ongoing notification. Uses a little more battery.",
                    store.liveWatch) {
                    store.liveWatch = it
                    if (it && Build.VERSION.SDK_INT >= 33 && !allowed) ask.launch(Manifest.permission.POST_NOTIFICATIONS)
                    LiveWatchService.apply(context)
                    tick++
                }
                Text("Otherwise Android lets Idlebeat check in the background about every:", color = C.muted, fontSize = 13.5.sp,
                    modifier = Modifier.padding(top = 10.dp, bottom = 6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf(15 to "15 min", 30 to "30 min", 60 to "1 hour", 0 to "Off").forEach { (m, label) ->
                        FilterChip(store.interval == m, { store.interval = m; PollWorker.schedule(context); tick++ }, { Text(label) }, colors = chipColors())
                    }
                }
                Text("Nothing goes through Google or any cloud: the phone asks your server directly, over Tailscale.",
                    color = C.faint, fontSize = 12.5.sp, modifier = Modifier.padding(top = 8.dp))

                Section("Dashboard")
                Toggle("Group by folder", "Sessions sit under the project folder they work in.", store.grouping) { store.grouping = it; tick++ }

                Section("Servers")
                model.servers.forEach { s ->
                    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable { model.sheet = Sheet.AddServer(edit = s) }
                        .padding(vertical = 10.dp, horizontal = 4.dp)) {
                        Column(Modifier.weight(1f)) {
                            Text(s.name, fontWeight = FontWeight.SemiBold)
                            Text(s.url.removePrefix("http://").trimEnd('/') + (model.boards[s.id]?.let { " · server ${it.version} · ${it.role}" } ?: ""),
                                color = C.faint, fontSize = 12.5.sp)
                        }
                        Text("Edit", color = C.muted)
                    }
                }
                TextButton(onClick = { model.sheet = Sheet.AddServer() }, contentPadding = PaddingValues(4.dp)) { Text("Add a server", color = C.accent) }

                Section("About")
                Text("Idlebeat ${BuildConfig.VERSION_NAME}. The heartbeat of every coding agent, on every machine.", color = C.muted, fontSize = 13.5.sp)
                TextButton(onClick = {
                    context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/OpenVibes/idlebeat")))
                }, contentPadding = PaddingValues(4.dp)) { Text("github.com/OpenVibes/idlebeat", color = C.accent) }
                Spacer(Modifier.heightIn(24.dp))
            }
        }
    }
}

@Composable
private fun key(k: Any, content: @Composable () -> Unit) = androidx.compose.runtime.key(k) { content() }

@Composable
private fun Section(title: String) {
    Kicker(title, Modifier.padding(top = 18.dp, bottom = 6.dp, start = 4.dp))
}

@Composable
private fun Toggle(title: String, text: String, on: Boolean, set: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable { set(!on) }.padding(vertical = 10.dp, horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f).padding(end = 12.dp)) {
            Text(title, fontWeight = FontWeight.SemiBold, fontSize = 15.5.sp)
            Text(text, color = C.faint, fontSize = 13.sp)
        }
        Switch(on, set, colors = SwitchDefaults.colors(checkedTrackColor = C.accent, checkedThumbColor = C.accentInk,
            uncheckedTrackColor = C.panel2, uncheckedBorderColor = C.line2))
    }
}
