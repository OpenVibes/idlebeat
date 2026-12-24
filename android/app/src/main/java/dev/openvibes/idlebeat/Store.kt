package dev.openvibes.idlebeat

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.security.KeyStore
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

data class Server(val id: String, val name: String, val url: String)

/**
 * Saved servers, their account keys and the app's settings.
 * Keys are encrypted with an AES key that never leaves Android's Keystore; the rest is plain preferences.
 */
class Store(context: Context) {
    private val prefs: SharedPreferences = context.applicationContext.getSharedPreferences("idlebeat", Context.MODE_PRIVATE)

    // ---------------------------------------------------------------- servers

    fun servers(): List<Server> {
        val arr = try { JSONArray(prefs.getString("servers", "[]")) } catch (e: Exception) { JSONArray() }
        return (0 until arr.length()).mapNotNull { i ->
            arr.optJSONObject(i)?.let { Server(it.optString("id"), it.optString("name"), it.optString("url")) }
        }
    }

    fun server(id: String) = servers().firstOrNull { it.id == id }

    private fun saveServers(list: List<Server>) {
        val arr = JSONArray()
        list.forEach { arr.put(JSONObject().put("id", it.id).put("name", it.name).put("url", it.url)) }
        prefs.edit().putString("servers", arr.toString()).apply()
    }

    /** Adds a server, or updates the one with the same address. Returns its id. */
    fun put(name: String, url: String, key: String?): String {
        val list = servers().toMutableList()
        val old = list.indexOfFirst { it.url == url }
        val id = if (old >= 0) list[old].id else UUID.randomUUID().toString().take(8)
        val entry = Server(id, name.ifBlank { url.removePrefix("http://").removePrefix("https://").trimEnd('/') }, url)
        if (old >= 0) list[old] = entry else list += entry
        saveServers(list)
        if (key != null) setKey(id, key)
        return id
    }

    fun rename(id: String, name: String) = saveServers(servers().map { if (it.id == id) it.copy(name = name) else it })

    fun remove(id: String) {
        saveServers(servers().filterNot { it.id == id })
        prefs.edit().remove("key.$id").remove("cursor.$id").remove("folders.$id").remove("model.$id").apply()
        if (lastServer == id) lastServer = ""
    }

    fun key(id: String): String? = prefs.getString("key.$id", null)?.let { decrypt(it) }
    fun setKey(id: String, key: String) = prefs.edit().putString("key.$id", encrypt(key)).apply()

    fun api(id: String): Api? {
        val s = server(id) ?: return null
        val k = key(id) ?: return null
        return Api(s, k)
    }

    var lastServer: String
        get() = prefs.getString("last", "") ?: ""
        set(v) = prefs.edit().putString("last", v).apply()

    // ---------------------------------------------------------------- event feed position, per server

    fun cursor(id: String): Pair<String, Long> {
        val raw = prefs.getString("cursor.$id", "") ?: ""
        val boot = raw.substringBefore(':', "")
        return boot to (raw.substringAfter(':', "0").toLongOrNull() ?: 0L)
    }

    fun setCursor(id: String, boot: String, seq: Long) = prefs.edit().putString("cursor.$id", "$boot:$seq").apply()

    // ---------------------------------------------------------------- folders used for new sessions

    fun folders(id: String): List<String> =
        (prefs.getString("folders.$id", "") ?: "").split('\n').filter { it.isNotBlank() }

    fun useFolder(id: String, folder: String) {
        val list = (listOf(folder) + folders(id).filter { it != folder }).take(6)
        prefs.edit().putString("folders.$id", list.joinToString("\n")).apply()
    }

    var lastAgent: String
        get() = prefs.getString("agent", "claude") ?: "claude"
        set(v) = prefs.edit().putString("agent", v).apply()

    /** The model and effort last used with an agent on a server, offered again next time. */
    fun usual(id: String, agent: String): Choice {
        val raw = (prefs.getString("model.$id", "") ?: "").split('\n').firstOrNull { it.startsWith("$agent\t") } ?: return Choice("", "")
        val parts = raw.split('\t')
        return Choice(parts.getOrElse(1) { "" }, parts.getOrElse(2) { "" })
    }

    fun setUsual(id: String, agent: String, choice: Choice) {
        val others = (prefs.getString("model.$id", "") ?: "").split('\n').filter { it.isNotEmpty() && !it.startsWith("$agent\t") }
        val line = listOf(agent, choice.model.orEmpty(), choice.effort.orEmpty()).joinToString("\t")
        prefs.edit().putString("model.$id", (others + line).joinToString("\n")).apply()
    }

    // ---------------------------------------------------------------- settings

    /** The hierarchy as a list of cards instead of the chart. */
    var crewAsList: Boolean
        get() = prefs.getBoolean("crew.list", false)
        set(on) = prefs.edit().putBoolean("crew.list", on).apply()

    fun notify(channel: String): Boolean = prefs.getBoolean("notify.$channel", channel != CH_SESSIONS)
    fun setNotify(channel: String, on: Boolean) = prefs.edit().putBoolean("notify.$channel", on).apply()

    /** Minutes between background checks; 0 = off. Android runs them no more often than every 15 minutes. */
    var interval: Int
        get() = prefs.getInt("interval", 15)
        set(v) = prefs.edit().putInt("interval", v).apply()

    var liveWatch: Boolean
        get() = prefs.getBoolean("live", false)
        set(v) = prefs.edit().putBoolean("live", v).apply()

    var grouping: Boolean
        get() = prefs.getBoolean("group", true)
        set(v) = prefs.edit().putBoolean("group", v).apply()

    // ---------------------------------------------------------------- Keystore

    private fun secretKey(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    private fun encrypt(plain: String): String {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, secretKey())
        val out = c.iv + c.doFinal(plain.toByteArray())
        return Base64.encodeToString(out, Base64.NO_WRAP)
    }

    private fun decrypt(stored: String): String? = try {
        val raw = Base64.decode(stored, Base64.NO_WRAP)
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, raw, 0, 12))
        String(c.doFinal(raw, 12, raw.size - 12))
    } catch (e: Exception) {
        null
    }

    companion object {
        private const val ALIAS = "idlebeat-keys"
    }
}
