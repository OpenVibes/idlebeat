package dev.openvibes.idlebeat

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

class ApiException(val code: Int, message: String) : IOException(message)

/** The server's JSON API. Every call needs the account key; downloads use signed links instead. */
class Api(val server: Server, private val key: String) {

    private fun open(path: String, method: String, timeout: Int): HttpURLConnection {
        val c = URL(server.url.trimEnd('/') + path).openConnection() as HttpURLConnection
        c.requestMethod = method
        c.connectTimeout = 6000
        c.readTimeout = timeout
        c.useCaches = false
        c.setRequestProperty("Authorization", "Bearer $key")
        c.setRequestProperty("Accept", "application/json")
        return c
    }

    private suspend fun call(path: String, body: JSONObject? = null, timeout: Int = 12000): JSONObject =
        withContext(Dispatchers.IO) {
            val c = open(path, if (body == null) "GET" else "POST", timeout)
            try {
                if (body != null) {
                    val bytes = body.toString().toByteArray()
                    c.doOutput = true
                    c.setRequestProperty("Content-Type", "application/json")
                    c.setFixedLengthStreamingMode(bytes.size)
                    c.outputStream.use { it.write(bytes) }
                }
                val code = c.responseCode
                val stream = if (code in 200..299) c.inputStream else c.errorStream
                val text = stream?.use { it.readBytes().decodeToString() }.orEmpty()
                if (code !in 200..299) {
                    val reason = try { JSONObject(text).optString("error", text) } catch (e: Exception) { text }
                    throw ApiException(code, reason.trim('"').ifEmpty { "HTTP $code" })
                }
                if (text.isBlank()) JSONObject() else JSONObject(text)
            } catch (e: ApiException) {
                throw e
            } catch (e: IOException) {
                throw ApiException(0, "Can't reach ${server.name}. Is Tailscale on?")
            } catch (e: org.json.JSONException) {
                throw ApiException(0, "${server.name} sent something that isn't Idlebeat's API")
            } finally {
                c.disconnect()
            }
        }

    private fun q(v: Any) = URLEncoder.encode(v.toString(), "UTF-8")

    suspend fun dashboard() = Parse.dashboard(call("/api/sessions"))
    suspend fun conversation(pid: Int, subagent: String = "") =
        Parse.conversation(call("/api/conversation?pid=$pid" + if (subagent.isNotEmpty()) "&subagent=${q(subagent)}" else ""))
    suspend fun screen(pid: Int) = call("/api/screen?pid=$pid").optString("text")
    suspend fun inbox() = Parse.inbox(call("/api/inbox"))
    suspend fun events(since: Long, boot: String) =
        Parse.feed(call("/api/events?since=$since" + if (boot.isNotEmpty()) "&boot=${q(boot)}" else "", timeout = 8000))
    suspend fun export(pid: Int): String = call("/api/export?pid=$pid").optString("url")

    suspend fun send(pid: Int, text: String) { call("/api/send", JSONObject().put("pid", pid).put("text", text), 20000) }
    suspend fun key(pid: Int, key: String) { call("/api/keys", JSONObject().put("pid", pid).put("key", key)) }
    suspend fun start(provider: String, cwd: String, prompt: String): String =
        call("/api/start", JSONObject().put("provider", provider).put("cwd", cwd).put("prompt", prompt), 20000).optString("name")
    suspend fun stop(name: String) { call("/api/stop", JSONObject().put("name", name)) }
    suspend fun handoff(pid: Int, provider: String, mode: String, note: String): String =
        call("/api/handoff", JSONObject().put("pid", pid).put("provider", provider).put("mode", mode).put("note", note), 30000)
            .optString("name")
    suspend fun seen() { call("/api/inbox/seen", JSONObject()) }
    suspend fun delete(id: String) { call("/api/inbox/delete", JSONObject().put("id", id)) }

    /** A signed /dl/ link → an absolute URL that needs no header. */
    fun absolute(link: String) = server.url.trimEnd('/') + link
}
