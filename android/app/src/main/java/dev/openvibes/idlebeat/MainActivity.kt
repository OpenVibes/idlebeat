package dev.openvibes.idlebeat

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Text
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dev.openvibes.idlebeat.ui.BoardScreen
import dev.openvibes.idlebeat.ui.C
import dev.openvibes.idlebeat.ui.ChatScreen
import dev.openvibes.idlebeat.ui.IdlebeatTheme
import dev.openvibes.idlebeat.ui.InboxScreen
import dev.openvibes.idlebeat.ui.ServersScreen
import dev.openvibes.idlebeat.ui.SettingsScreen
import dev.openvibes.idlebeat.ui.Sheets
import dev.openvibes.idlebeat.ui.SubScreen

class MainActivity : ComponentActivity() {
    private val model: AppModel by viewModels()
    private val askNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(SystemBarStyle.dark(android.graphics.Color.TRANSPARENT), SystemBarStyle.dark(android.graphics.Color.TRANSPARENT))
        super.onCreate(savedInstanceState)
        Notify.channels(this)
        PollWorker.schedule(this)
        LiveWatchService.apply(this)
        if (savedInstanceState == null) handle(intent)
        setContent {
            IdlebeatTheme {
                val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateFlow.collectAsStateWithLifecycle()
                val resumed = lifecycle.isAtLeast(Lifecycle.State.RESUMED)
                BackHandler(enabled = model.sheet != null || model.stack.size > 1 || (model.screen is Screen.Board && model.servers.size > 1)) {
                    model.back()
                }
                CompositionLocalProvider(LocalContentColor provides C.text) {
                Box(Modifier.fillMaxSize().background(C.bg)) {
                    AnimatedContent(
                        targetState = model.screen,
                        transitionSpec = { (fadeIn() + slideInHorizontally { it / 12 }) togetherWith fadeOut() },
                        label = "screen",
                    ) { screen ->
                        when (screen) {
                            is Screen.Servers -> ServersScreen(model, resumed)
                            is Screen.Board -> BoardScreen(model, screen.server, resumed)
                            is Screen.Chat -> ChatScreen(model, screen.server, screen.pid, screen.tab, resumed)
                            is Screen.Sub -> SubScreen(model, screen.server, screen.pid, screen.id, screen.title, resumed)
                            is Screen.Inbox -> InboxScreen(model, screen.server, resumed)
                            is Screen.Settings -> SettingsScreen(model)
                        }
                    }
                    Sheets(model)
                    model.toast?.let { text ->
                        Text(
                            text, color = C.text, fontSize = 14.sp,
                            modifier = Modifier.align(Alignment.BottomCenter).navigationBarsPadding().padding(bottom = 90.dp, start = 24.dp, end = 24.dp)
                                .clip(RoundedCornerShape(10.dp)).background(C.panel2)
                                .border(1.dp, C.line2, RoundedCornerShape(10.dp)).padding(horizontal = 14.dp, vertical = 10.dp),
                        )
                    }
                }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    override fun onResume() {
        super.onResume()
        // Ask for notifications once there is something to notify about.
        if (Build.VERSION.SDK_INT >= 33 && model.servers.isNotEmpty() && !Notify.allowed(this)) {
            val prefs = getSharedPreferences("idlebeat", MODE_PRIVATE)
            if (!prefs.getBoolean("asked.notifications", false)) {
                prefs.edit().putBoolean("asked.notifications", true).apply()
                askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    private fun handle(intent: Intent?) {
        intent ?: return
        // idlebeat://add?server=…&name=…&key=…: confirm in the Add server sheet, never saved silently.
        intent.data?.let { uri ->
            val p = pairing(uri.toString(), model.anyHost)
            if (p != null) model.sheet = Sheet.AddServer(pairing = p)
            else model.say("That pairing link isn't valid")
            return
        }
        if (BuildConfig.DEBUG) testHooks(intent)
        val server = intent.getStringExtra(EXTRA_SERVER) ?: return
        if (model.store.server(server) == null) return
        val pid = intent.getIntExtra(EXTRA_PID, 0)
        when (intent.getStringExtra(EXTRA_OPEN)) {
            "session" -> { model.home(); model.replace(Screen.Board(server)); if (pid != 0) model.open(Screen.Chat(server, pid)) }
            "handoff" -> { model.home(); model.replace(Screen.Board(server)); model.open(Screen.Chat(server, pid)); model.sheet = Sheet.Handoff(server, pid) }
            "inbox" -> { model.home(); model.replace(Screen.Board(server)); model.open(Screen.Inbox(server)) }
            "dashboard" -> { model.home(); model.replace(Screen.Board(server)) }
        }
    }

    /**
     * Debug builds only, for layout checks against a throwaway server (the demo: 10.0.2.2:8841, key demo):
     *   adb shell am start -n dev.openvibes.idlebeat/.MainActivity --es test_server http://10.0.2.2:8841 --es test_key demo
     *       --es test_open board|servers|chat:<pid>|terminal:<pid>|subs:<pid>|sub:<pid>:<id>|inbox|settings|new|handoff:<pid>|add
     */
    private fun testHooks(intent: Intent) {
        val url = intent.getStringExtra("test_server")?.let { serverUrl(it, true) }
        val key = intent.getStringExtra("test_key")
        if (url != null && key != null) {
            val id = model.store.put(intent.getStringExtra("test_name") ?: "Demo", url, key)
            model.store.setCursor(id, "", 0)
            model.reloadServers()
            model.stack.clear()
            model.stack += Screen.Board(id)
        }
        val open = intent.getStringExtra("test_open") ?: return
        val server = model.servers.firstOrNull()?.id ?: return
        val parts = open.split(":")
        val pid = parts.getOrNull(1)?.toIntOrNull() ?: 0
        model.sheet = null
        model.stack.clear()
        model.stack += Screen.Board(server)
        when (parts[0]) {
            "servers" -> { model.stack.clear(); model.stack += Screen.Servers }
            "chat" -> model.open(Screen.Chat(server, pid))
            "terminal" -> model.open(Screen.Chat(server, pid, 1))
            "subs" -> model.open(Screen.Chat(server, pid, 2))
            "sub" -> model.open(Screen.Sub(server, pid, parts.getOrNull(2).orEmpty(), "Subagent"))
            "inbox" -> model.open(Screen.Inbox(server))
            "settings" -> model.open(Screen.Settings)
            "new" -> model.sheet = Sheet.NewSession(server)
            "handoff" -> { model.open(Screen.Chat(server, pid)); model.sheet = Sheet.Handoff(server, pid) }
            "add" -> model.sheet = Sheet.AddServer()
        }
    }
}
