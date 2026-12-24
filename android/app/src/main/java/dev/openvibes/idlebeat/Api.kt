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

    private fun q(ref: Ref) = if (ref.running) "pid=${ref.pid}" else "key=${q(ref.key)}"
    private fun JSONObject.about(ref: Ref) = if (ref.running) put("pid", ref.pid) else put("key", ref.key)
    /** Left out when null: "keep what it has". An empty string is the agent's own default. */
    private fun JSONObject.put(choice: Choice) = apply {
        choice.model?.let { put("model", it) }
        choice.effort?.let { put("effort", it) }
    }

    suspend fun dashboard() = Parse.dashboard(call("/api/sessions"))
    suspend fun conversation(ref: Ref, subagent: String = "") =
        Parse.conversation(call("/api/conversation?${q(ref)}" + if (subagent.isNotEmpty()) "&subagent=${q(subagent)}" else "", timeout = 20000))
    suspend fun screen(pid: Int) = call("/api/screen?pid=$pid").optString("text")
    suspend fun inbox() = Parse.inbox(call("/api/inbox"))
    suspend fun events(since: Long, boot: String) =
        Parse.feed(call("/api/events?since=$since" + if (boot.isNotEmpty()) "&boot=${q(boot)}" else "", timeout = 8000))
    suspend fun export(ref: Ref): String = call("/api/export?${q(ref)}", timeout = 20000).optString("url")
    suspend fun history(agent: String, query: String, oneShot: Boolean, offset: Int, limit: Int = 40) =
        Parse.history(call("/api/history?offset=$offset&limit=$limit" + (if (agent.isNotEmpty()) "&agent=${q(agent)}" else "") +
            (if (query.isNotEmpty()) "&q=${q(query)}" else "") + (if (oneShot) "&one_shot=1" else ""), timeout = 20000))
    suspend fun jobs() = Parse.jobs(call("/api/jobs"))

    suspend fun catalog() = Parse.catalog(call("/api/agents", timeout = 30000))
    suspend fun refreshCatalog() = Parse.catalog(call("/api/agents/refresh", JSONObject(), 30000))
    /** [editing] is the id of the custom agent being changed, or empty for a new one. */
    suspend fun saveAgent(spec: Spec, editing: String): Agent {
        val fields = JSONObject().apply { spec.fields.forEach { (k, v) -> put(k, v) } }
        return Parse.agent(call("/api/agents/save", JSONObject().put("agent", fields).put("editing", editing), 20000).getJSONObject("agent"))
    }
    suspend fun deleteAgent(id: String) { call("/api/agents/delete", JSONObject().put("id", id)) }

    suspend fun send(pid: Int, text: String) { call("/api/send", JSONObject().put("pid", pid).put("text", text), 20000) }
    suspend fun key(pid: Int, key: String) { call("/api/keys", JSONObject().put("pid", pid).put("key", key)) }
    suspend fun stop(name: String) { call("/api/stop", JSONObject().put("name", name)) }
    /** Starting, carrying on and compacting return the new tmux session's name, or the job's id. */
    suspend fun start(provider: String, cwd: String, prompt: String, choice: Choice): String =
        call("/api/start", JSONObject().put("provider", provider).put("cwd", cwd).put("prompt", prompt).put(choice), 30000).optString("name")
    suspend fun carryOn(ref: Ref, provider: String, way: Way, note: String, cwd: String, choice: Choice): String =
        call("/api/handoff", JSONObject().about(ref).put("provider", provider).put("mode", way.name.lowercase()).put("note", note).put(choice)
            .apply { if (way == Way.HANDOFF && cwd.isNotEmpty()) put("cwd", cwd) }, 60000).optString("name")
    suspend fun switch(pid: Int, choice: Choice, force: Boolean) {
        call("/api/switch", JSONObject().put("pid", pid).put(choice).put("force", force), 60000)
    }
    suspend fun compactHere(pid: Int, note: String) {
        call("/api/compact", JSONObject().put("pid", pid).put("here", true).put("note", note), 20000)
    }
    suspend fun compact(ref: Ref, writer: String, writing: Choice, reader: String, reading: Choice, note: String, stop: Boolean, cwd: String): String =
        call("/api/compact", JSONObject().about(ref).put("provider", writer).put(writing).put("note", note).put("stop", stop).put("cwd", cwd)
            .put("into", JSONObject().put("provider", reader).put(reading)), 30000).optJSONObject("job")?.optString("id").orEmpty()
    suspend fun crew() = CrewParse.crew(call("/api/crew"))
    /** Takes one agent out of the tree, or without an id everyone who is finished. */
    suspend fun crewForget(id: String = "") { call("/api/crew/forget", if (id.isEmpty()) JSONObject().put("finished", true) else JSONObject().put("ref", id)) }
    suspend fun crewMove(id: String, boss: String) { call("/api/crew/move", JSONObject().put("ref", id).put("boss", boss)) }
    suspend fun crewJuice(url: String, key: String) { call("/api/crew/juice", JSONObject().put("url", url).put("key", key), 15000) }
    suspend fun seen() { call("/api/inbox/seen", JSONObject()) }
    suspend fun delete(id: String) { call("/api/inbox/delete", JSONObject().put("id", id)) }

    /** A signed /dl/ link → an absolute URL that needs no header. */
    fun absolute(link: String) = server.url.trimEnd('/') + link
}
