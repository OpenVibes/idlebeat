package dev.openvibes.idlebeat

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.RemoteInput
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

const val ACCENT = 0xFFC6F36B.toInt()
const val EXTRA_OPEN = "open"         // session | inbox | hierarchy | dashboard
const val EXTRA_SERVER = "server"
const val EXTRA_PID = "pid"
const val EXTRA_REPLY = "reply"
const val EXTRA_NOTIFICATION = "notification"

object Notify {
    fun channels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java)
        listOf(
            NotificationChannel(CH_FINISHED, "Agent finished", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "A session finished its turn and waits for your next message"
            },
            NotificationChannel(CH_WAITING, "Agent needs you", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "A session asks for permission or an answer"
            },
            NotificationChannel(CH_LIMIT, "Usage limits", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "A session stopped at its usage limit"
            },
            NotificationChannel(CH_DOWN, "Agent went down", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "An agent of the hierarchy stopped before its work was done"
            },
            NotificationChannel(CH_FILES, "Files and notes", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Files and notes your agents sent with Idlebeat's MCP tools"
            },
            NotificationChannel(CH_SESSIONS, "Sessions started and ended", NotificationManager.IMPORTANCE_LOW),
            NotificationChannel(CH_WATCH, "Live watch", NotificationManager.IMPORTANCE_MIN).apply {
                description = "The ongoing notification while Idlebeat watches your servers"
                setShowBadge(false)
            },
        ).forEach(nm::createNotificationChannel)
    }

    fun allowed(context: Context): Boolean =
        NotificationManagerCompat.from(context).areNotificationsEnabled() &&
            (Build.VERSION.SDK_INT < 33 ||
                ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED)

    fun openIntent(context: Context, open: String, server: String, pid: Int = 0, code: Int = 0): PendingIntent {
        val i = Intent(context, MainActivity::class.java)
            .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(EXTRA_OPEN, open).putExtra(EXTRA_SERVER, server).putExtra(EXTRA_PID, pid)
        return PendingIntent.getActivity(context, code, i, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }

    private fun idFor(server: Server, e: Event): Int =
        if (e.kind == "file" || e.kind == "note") ("${server.id}/item/${e.itemId}/${e.seq}").hashCode()
        else if (e.kind == "down") ("${server.id}/down/${e.seq}").hashCode()
        else ("${server.id}/${e.pid}").hashCode()   // one notification per session: the newest news replaces the older

    fun event(context: Context, server: Server, e: Event, home: String = "") {
        if (!allowed(context)) return
        val alert = alertFor(e, server.name, home) ?: return
        val id = idFor(server, e)
        val open = if (e.kind == "file" || e.kind == "note") openIntent(context, "inbox", server.id, 0, id)
        else if (e.kind == "down") openIntent(context, "hierarchy", server.id, 0, id)
        else openIntent(context, "session", server.id, e.pid, id)
        val b = NotificationCompat.Builder(context, alert.channel)
            .setSmallIcon(R.drawable.ic_stat_idlebeat)
            .setColor(ACCENT)
            .setContentTitle(alert.title)
            .setContentText(alert.body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(alert.body))
            .setSubText(server.name)
            .setWhen((e.at * 1000).toLong())
            .setShowWhen(true)
            .setAutoCancel(true)
            .setContentIntent(open)
            .setCategory(if (e.kind == "file" || e.kind == "note") NotificationCompat.CATEGORY_MESSAGE else NotificationCompat.CATEGORY_STATUS)
        if (alert.canReply) {
            val reply = Intent(context, ReplyReceiver::class.java)
                .putExtra(EXTRA_SERVER, server.id).putExtra(EXTRA_PID, e.pid).putExtra(EXTRA_NOTIFICATION, id)
            val pi = PendingIntent.getBroadcast(context, id, reply, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE)
            val input = RemoteInput.Builder(EXTRA_REPLY).setLabel("Message ${agentName(e.provider)}…").build()
            b.addAction(
                NotificationCompat.Action.Builder(R.drawable.ic_stat_idlebeat, "Reply", pi)
                    .addRemoteInput(input).setAllowGeneratedReplies(false).build()
            )
        }
        if (e.kind == "limit") {
            b.addAction(R.drawable.ic_stat_idlebeat, "Continue in another agent",
                openIntent(context, "handoff", server.id, e.pid, id + 1))
        }
        try {
            NotificationManagerCompat.from(context).notify(id, b.build())
        } catch (e: SecurityException) {
            // permission withdrawn between the check and here
        }
    }

    fun sent(context: Context, id: Int, text: String, ok: Boolean) {
        if (!allowed(context)) return
        val b = NotificationCompat.Builder(context, CH_FINISHED)
            .setSmallIcon(R.drawable.ic_stat_idlebeat)
            .setColor(ACCENT)
            .setContentTitle(if (ok) "Sent" else "Couldn't send")
            .setContentText(text)
            .setTimeoutAfter(if (ok) 4000 else 0)
            .setOnlyAlertOnce(true)
            .setSilent(true)
        try { NotificationManagerCompat.from(context).notify(id, b.build()) } catch (e: SecurityException) { }
    }
}

/** Reads every server's event feed and posts what changed. Used by the app, the background job and live watch. */
object Feeds {
    /** Ask once per server; [quietPid] is the session open on screen, which needs no notification. */
    suspend fun poll(context: Context, quietServer: String = "", quietPid: Int = 0): Int {
        val store = Store(context)
        var posted = 0
        for (server in store.servers()) {
            val api = store.api(server.id) ?: continue
            val (boot, seq) = store.cursor(server.id)
            val feed = try { api.events(seq, boot) } catch (e: Exception) { continue }
            store.setCursor(server.id, feed.boot, feed.seq)
            for (e in feed.events) {
                val alert = alertFor(e, server.name) ?: continue
                if (!store.notify(alert.channel)) continue
                if (server.id == quietServer && e.pid != 0 && e.pid == quietPid) continue
                Notify.event(context, server, e)
                posted++
            }
        }
        return posted
    }
}

class PollWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        Feeds.poll(applicationContext)
        return Result.success()
    }

    companion object {
        private const val NAME = "idlebeat-feed"

        fun schedule(context: Context) {
            val wm = WorkManager.getInstance(context)
            val minutes = Store(context).interval
            if (minutes <= 0) {
                wm.cancelUniqueWork(NAME)
                return
            }
            val request = PeriodicWorkRequestBuilder<PollWorker>(minutes.toLong().coerceAtLeast(15), TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            wm.enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.UPDATE, request)
        }
    }
}
