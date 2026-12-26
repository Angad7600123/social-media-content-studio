package studio.phonemedia

import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.security.MessageDigest
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

data class Pairing(val host: String, val pin: String, val token: String)

object PairingStore {
    private const val alias = "phone-media-pairing-v1"

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = store.getKey(alias, null)
        if (existing is SecretKey) return existing
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(alias,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        return generator.generateKey()
    }

    fun save(context: Context, pairing: Pairing) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val payload = JSONObject().put("host", pairing.host).put("pin", pairing.pin)
            .put("token", pairing.token).toString().toByteArray(Charsets.UTF_8)
        val encrypted = cipher.doFinal(payload)
        val preferences = context.getSharedPreferences("phone_media_pairing", Context.MODE_PRIVATE)
        check(preferences.edit().putString("iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString("data", Base64.encodeToString(encrypted, Base64.NO_WRAP)).commit())
    }

    fun load(context: Context): Pairing? {
        val preferences = context.getSharedPreferences("phone_media_pairing", Context.MODE_PRIVATE)
        val encoded = preferences.getString("data", null) ?: return null
        val iv = preferences.getString("iv", null) ?: return null
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, Base64.decode(iv, Base64.NO_WRAP)))
        val payload = JSONObject(String(cipher.doFinal(Base64.decode(encoded, Base64.NO_WRAP)), Charsets.UTF_8))
        return Pairing(payload.getString("host"), payload.getString("pin"), payload.getString("token"))
    }

    fun clear(context: Context) {
        context.getSharedPreferences("phone_media_pairing", Context.MODE_PRIVATE).edit().clear().commit()
        KeyStore.getInstance("AndroidKeyStore").apply { load(null); deleteEntry(alias) }
    }
}

object PairedClient {
    @Volatile
    var lastTransport: String = ""
        private set

    private fun portOf(host: String): Int {
        val idx = host.lastIndexOf(':')
        return if (idx >= 0) host.substring(idx + 1).toIntOrNull()?.takeIf { it in 1..65535 } ?: 8768 else 8768
    }

    private fun classifyHost(host: String): String {
        if (host.startsWith("127.")) return "USB ADB"
        val ip = host.substringBefore(':').split('.')
        if (ip.size == 4) {
            val a = ip[0].toIntOrNull()
            val b = ip[1].toIntOrNull()
            if (a == 100 && b != null && b in 64..127) return "Tailscale"
        }
        return "LAN"
    }

    fun usbTunnelReachable(context: Context): Boolean {
        val pairing = try { PairingStore.load(context) } catch (_: Exception) { null } ?: return false
        val port = portOf(pairing.host)
        return try {
            java.net.Socket().use { sock ->
                sock.connect(java.net.InetSocketAddress("127.0.0.1", port), 350)
            }
            true
        } catch (_: Exception) {
            false
        }
    }

    private fun activeHost(context: Context, pairing: Pairing): String {
        val port = portOf(pairing.host)
        val useUsb = try {
            java.net.Socket().use { sock ->
                sock.connect(java.net.InetSocketAddress("127.0.0.1", port), 350)
            }
            true
        } catch (_: Exception) {
            false
        }
        val chosen = if (useUsb) "127.0.0.1:$port" else pairing.host
        lastTransport = classifyHost(chosen)
        return chosen
    }

    private fun workRequest(context: Context, path: String, body: ByteArray, connectTimeoutMs: Int = 15000, readTimeoutMs: Int = 60000): JSONObject {
        val pairing = PairingStore.load(context) ?: error("Phone is not paired")
        val targetHost = activeHost(context, pairing)
        val connection = PinnedConnection.openPinned(targetHost, pairing.pin, path, connectTimeoutMs, readTimeoutMs)
        try {
            connection.setFixedLengthStreamingMode(body.size)
            connection.setRequestProperty("Authorization", "Bearer " + pairing.token)
            connection.setRequestProperty("X-Device", CameraScanner.deviceId(context))
            connection.setRequestProperty("X-Phone-Media-Protocol", "3")
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body) }
            if (connection.responseCode != 200) error("Remote work request failed (${connection.responseCode})")
            return JSONObject(connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() })
        } finally { connection.disconnect() }
    }

    fun fetchStatus(context: Context): JSONObject {
        return workRequest(context, "/status", "{}".toByteArray(), connectTimeoutMs = 5000, readTimeoutMs = 8000)
    }

    fun fetchTrashQueue(context: Context): JSONObject {
        return workRequest(context, "/trash-queue", "{}".toByteArray(), connectTimeoutMs = 8000, readTimeoutMs = 15000)
    }

    fun confirmTrash(context: Context, trashed: org.json.JSONArray, missing: org.json.JSONArray): JSONObject {
        val body = JSONObject().put("trashed", trashed).put("missing", missing).toString().toByteArray(Charsets.UTF_8)
        return workRequest(context, "/trash-confirm", body, connectTimeoutMs = 8000, readTimeoutMs = 15000)
    }

    fun pendingWork(context: Context): JSONObject? {
        val work = workRequest(context, "/work", "{}".toByteArray()).optJSONObject("work") ?: return null
        if (work.optString("action") !in setOf("scan_camera", "scan_all", "preview_item", "original_item")) error("Unsupported remote action")
        val id = work.getString("id")
        require(id.matches(Regex("[a-f0-9-]{36}")))
        return work
    }

    fun completeScan(context: Context, id: String) {
        workRequest(context, "/work/complete", JSONObject().put("id", id).toString().toByteArray(Charsets.UTF_8))
    }

    fun pair(context: Context, host: String, pin: String, code: String) {
        val connection = PinnedConnection.openPinned(host, pin, "/pair")
        try {
            connection.setFixedLengthStreamingMode(0)
            connection.setRequestProperty("X-Phone-Code", code)
            connection.setRequestProperty("X-Device", CameraScanner.deviceId(context))
            connection.outputStream.close()
            if (connection.responseCode != 200) error("Pairing failed")
            val payload = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val token = JSONObject(payload).getString("token")
            require(token.length in 32..256)
            PairingStore.save(context, Pairing(host, pin, token))
        } finally { connection.disconnect() }
    }

    fun send(context: Context, file: File, workId: String? = null, stopped: () -> Boolean = { false }) {
        val pairing = PairingStore.load(context) ?: error("Phone is not paired")
        require(file.length() in 1L..100_000_000L) { "Preview bundle size invalid (${file.length()} bytes)" }
        val connection = PinnedConnection.openPinned(activeHost(context, pairing), pairing.pin, "/preview-bundle")
        try {
            connection.setFixedLengthStreamingMode(file.length())
            connection.setRequestProperty("Authorization", "Bearer " + pairing.token)
            connection.setRequestProperty("X-Device", CameraScanner.deviceId(context))
            connection.setRequestProperty("X-Phone-Media-Protocol", "3")
            if (workId != null) {
                require(workId.matches(Regex("[a-f0-9-]{36}")))
                connection.setRequestProperty("X-Work-Id", workId)
            }
            connection.setRequestProperty("Content-Type", "application/zip")
            connection.outputStream.use { output ->
                file.inputStream().use { input ->
                    val buffer = ByteArray(1024 * 1024)
                    while (true) {
                        if (stopped()) error("Transfer stopped")
                        val count = input.read(buffer)
                        if (count < 0) break
                        output.write(buffer, 0, count)
                    }
                }
            }
            if (connection.responseCode != 200) error("Preview transfer failed")
            connection.inputStream.close()
        } finally { connection.disconnect() }
    }

    private fun openOriginal(context: Context, uri: Uri): java.io.InputStream? {
        if (Build.VERSION.SDK_INT < 31) return context.contentResolver.openInputStream(uri)
        val options = Bundle().apply { putBoolean(MediaStore.EXTRA_ACCEPT_ORIGINAL_MEDIA_FORMAT, true) }
        val mime = context.contentResolver.getType(uri) ?: "application/octet-stream"
        return context.contentResolver.openTypedAssetFileDescriptor(uri, mime, options)?.createInputStream()
    }

    fun sendRequestedOriginal(context: Context, uri: Uri, revision: String, size: Long,
                              workId: String, stopped: () -> Boolean) {
        require(size in 1L..2_000_000_000L && workId.matches(Regex("[a-f0-9-]{36}")))
        require(MediaIdentity.revision(context, uri) == revision)
        val media = MediaIdentity.mediaUri(context, uri) ?: error("Original media unavailable")
        val original = MediaStore.setRequireOriginal(media)
        val digest = MessageDigest.getInstance("SHA-256")
        var length = 0L
        openOriginal(context, original)?.use { input ->
            val buffer = ByteArray(1024 * 1024)
            while (true) {
                if (stopped()) error("Transfer stopped")
                val count = input.read(buffer)
                if (count < 0) break
                length += count
                require(length <= size)
                digest.update(buffer, 0, count)
            }
        } ?: error("Original unavailable")
        require(length == size && MediaIdentity.revision(context, uri) == revision)
        require(pendingWork(context)?.optString("id") == workId)
        val checksum = digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
        val pairing = PairingStore.load(context) ?: error("Phone is not paired")
        val connection = PinnedConnection.openPinned(activeHost(context, pairing), pairing.pin, "/requested-original")
        try {
            connection.readTimeout = 300_000
            connection.setFixedLengthStreamingMode(size)
            connection.setRequestProperty("Authorization", "Bearer " + pairing.token)
            connection.setRequestProperty("X-Device", CameraScanner.deviceId(context))
            connection.setRequestProperty("X-Phone-Media-Protocol", "3")
            connection.setRequestProperty("X-Work-Id", workId)
            connection.setRequestProperty("X-Original-SHA256", checksum)
            connection.setRequestProperty("Content-Type", "application/octet-stream")
            connection.outputStream.use { output ->
                openOriginal(context, original)?.use { input ->
                    val buffer = ByteArray(1024 * 1024)
                    var sent = 0L
                    while (true) {
                        if (stopped()) error("Transfer stopped")
                        val count = input.read(buffer)
                        if (count < 0) break
                        sent += count
                        require(sent <= size)
                        output.write(buffer, 0, count)
                    }
                    require(sent == size)
                } ?: error("Original unavailable")
            }
            if (connection.responseCode != 200) error("Original transfer rejected")
            connection.inputStream.close()
        } finally { connection.disconnect() }
    }

    fun reconcile(context: Context, ids: Collection<String>, complete: Boolean): Set<String> {
        val pairing = PairingStore.load(context) ?: error("Phone is not paired")
        val body = JSONObject().put("ids", org.json.JSONArray(ids)).put("complete", complete)
            .toString().toByteArray(Charsets.UTF_8)
        val connection = PinnedConnection.openPinned(activeHost(context, pairing), pairing.pin, "/scope")
        try {
            connection.setFixedLengthStreamingMode(body.size)
            connection.setRequestProperty("Authorization", "Bearer " + pairing.token)
            connection.setRequestProperty("X-Device", CameraScanner.deviceId(context))
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body) }
            if (connection.responseCode != 200) error("Camera scope reconciliation failed")
            val payload = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val values = JSONObject(payload).getJSONArray("refresh")
            return (0 until values.length()).map { values.getString(it) }.toSet()
        } finally { connection.disconnect() }
    }

    fun sendHashes(context: Context, items: org.json.JSONArray) {
        val pairing = PairingStore.load(context) ?: error("Phone is not paired")
        val body = JSONObject().put("volume", "selection").put("items", items).toString().toByteArray(Charsets.UTF_8)
        require(body.size <= 100_000)
        val connection = PinnedConnection.openPinned(activeHost(context, pairing), pairing.pin, "/hashes")
        try {
            connection.setFixedLengthStreamingMode(body.size)
            connection.setRequestProperty("Authorization", "Bearer " + pairing.token)
            connection.setRequestProperty("X-Device", CameraScanner.deviceId(context))
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body) }
            if (connection.responseCode != 200) error("Hash recording failed")
            connection.inputStream.close()
        } finally { connection.disconnect() }
    }

    fun unpair(context: Context): Boolean {
        val pairing = PairingStore.load(context) ?: return false
        var remote = false
        try {
            val connection = PinnedConnection.openPinned(activeHost(context, pairing), pairing.pin, "/unpair")
            try {
                connection.setFixedLengthStreamingMode(0)
                connection.setRequestProperty("Authorization", "Bearer " + pairing.token)
                connection.setRequestProperty("X-Device", CameraScanner.deviceId(context))
                connection.outputStream.close()
                remote = connection.responseCode == 200
            } finally { connection.disconnect() }
        } finally { PairingStore.clear(context) }
        return remote
    }
}
