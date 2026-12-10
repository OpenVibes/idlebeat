package dev.openvibes.idlebeat

import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.provider.MediaStore
import androidx.core.app.NotificationCompat
import androidx.core.app.RemoteInput
import androidx.core.app.ServiceCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.net.HttpURLConnection
import java.net.URL

/**
 * Live watch: a foreground service that checks the servers every 15 seconds, so "finished" and "needs you"
 * arrive within seconds instead of at Android's next background slot. The user turns it on in Settings.
 */
class LiveWatchService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var loop: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            Store(this).liveWatch = false
            stopSelf()
            return START_NOT_STICKY
        }
        ServiceCompat.startForeground(this, ID, ongoing("Watching your agents…"),
            if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0)
        if (loop?.isActive != true) loop = scope.launch { watch() }
        return START_STICKY
    }

    private suspend fun watch() {
        val pulse = HashMap<String, Pulse>()
        while (scope.isActive) {
            Feeds.poll(this)
            val store = Store(this)
            val parts = ArrayList<String>()
            for (server in store.servers()) {
                val api = store.api(server.id) ?: continue
                val d = try { api.dashboard() } catch (e: Exception) { parts += "${server.name} unreachable"; continue }
                val p = pulse.getOrPut(server.id) { Pulse() }
                val now = System.currentTimeMillis()
                val states = d.sessions.map { p.state(it, now) }
                p.forget(d.sessions.map { it.pid }.toSet())
                val working = states.count { it == State.WORKING }
                val waiting = states.count { it == State.WAITING }
                parts += buildString {
                    append(server.name).append(": ")
                    append(if (d.sessions.isEmpty()) "no agents" else "$working working")
                    if (waiting > 0) append(", $waiting need you")
                    if (d.sessions.isNotEmpty()) append(", ${d.sessions.size - working - waiting} idle")
                }
            }
            val text = parts.joinToString(" · ").ifEmpty { "No servers yet" }
            try {
                androidx.core.app.NotificationManagerCompat.from(this).notify(ID, ongoing(text))
            } catch (e: SecurityException) { }
            delay(15_000)
        }
    }

    private fun ongoing(text: String) = NotificationCompat.Builder(this, CH_WATCH)
        .setSmallIcon(R.drawable.ic_stat_idlebeat)
        .setColor(ACCENT)
        .setContentTitle("Live watch")
        .setContentText(text)
        .setOngoing(true)
        .setOnlyAlertOnce(true)
        .setSilent(true)
        .setContentIntent(Notify.openIntent(this, "dashboard", Store(this).lastServer, 0, ID))
        .addAction(R.drawable.ic_stat_idlebeat, "Stop watching",
            PendingIntent.getService(this, 1, Intent(this, LiveWatchService::class.java).setAction(ACTION_STOP),
                PendingIntent.FLAG_IMMUTABLE))
        .build()

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        const val ID = 4242
        const val ACTION_STOP = "dev.openvibes.idlebeat.STOP_WATCH"

        fun apply(context: Context) {
            val i = Intent(context, LiveWatchService::class.java)
            if (Store(context).liveWatch && Store(context).servers().isNotEmpty()) context.startForegroundService(i)
            else context.stopService(i)
        }
    }
}

/** "Reply" on a notification: types the answer into the session's tmux pane, like the chat does. */
class ReplyReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val text = RemoteInput.getResultsFromIntent(intent)?.getCharSequence(EXTRA_REPLY)?.toString()?.trim().orEmpty()
        val server = intent.getStringExtra(EXTRA_SERVER).orEmpty()
        val pid = intent.getIntExtra(EXTRA_PID, 0)
        val id = intent.getIntExtra(EXTRA_NOTIFICATION, 0)
        if (text.isEmpty() || pid == 0) return
        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            val ok = try {
                Store(context).api(server)?.send(pid, text) != null
            } catch (e: Exception) {
                false
            }
            Notify.sent(context, id, text, ok)
            pending.finish()
        }
    }
}

/** Files from agents and exported chats: fetched from a signed link and saved in Downloads/Idlebeat. */
object Files {
    suspend fun save(context: Context, url: String, name: String, mime: String): Uri = withContext(Dispatchers.IO) {
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = 8000
        c.readTimeout = 60000
        try {
            if (c.responseCode !in 200..299) throw ApiException(c.responseCode, "The download link expired. Try again.")
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name.ifEmpty { "idlebeat-file" })
                put(MediaStore.Downloads.MIME_TYPE, mime.ifEmpty { "application/octet-stream" })
                put(MediaStore.Downloads.RELATIVE_PATH, "Download/Idlebeat")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val resolver = context.contentResolver
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw ApiException(0, "Android didn't let Idlebeat save to Downloads")
            resolver.openOutputStream(uri)!!.use { out -> c.inputStream.use { it.copyTo(out) } }
            values.clear()
            values.put(MediaStore.Downloads.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
            uri
        } finally {
            c.disconnect()
        }
    }

    fun view(context: Context, uri: Uri, mime: String): Boolean = try {
        context.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime.ifEmpty { "*/*" })
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    } catch (e: Exception) {
        false
    }

    fun share(context: Context, uri: Uri, mime: String, name: String = "") {
        val send = Intent(Intent.ACTION_SEND).setType(mime.ifEmpty { "*/*" }).putExtra(Intent.EXTRA_STREAM, uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        if (name.isNotEmpty()) {
            send.putExtra(Intent.EXTRA_TITLE, name)
            send.clipData = android.content.ClipData.newUri(context.contentResolver, name, uri)
        }
        context.startActivity(Intent.createChooser(send, null).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    /** A small picture for the inbox, from the link's inline form. */
    suspend fun thumbnail(url: String, size: Int = 160): Bitmap? = withContext(Dispatchers.IO) {
        try {
            val c = URL(if ('?' in url) "$url&inline=1" else "$url?inline=1").openConnection() as HttpURLConnection
            c.connectTimeout = 6000
            c.readTimeout = 15000
            val bytes = c.inputStream.use { it.readBytes() }
            c.disconnect()
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
            var sample = 1
            while (bounds.outWidth / (sample * 2) >= size && bounds.outHeight / (sample * 2) >= size) sample *= 2
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample })
        } catch (e: Exception) {
            null
        }
    }
}
