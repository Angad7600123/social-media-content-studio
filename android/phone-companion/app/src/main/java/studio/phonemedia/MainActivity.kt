package studio.phonemedia

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Bundle
import android.content.pm.PackageManager
import android.provider.OpenableColumns
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.EditText
import android.widget.TextView
import android.widget.ScrollView
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.net.URL
import java.net.InetAddress
import java.net.Inet4Address
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager
import java.util.UUID
import java.security.MessageDigest
import java.time.Instant
import java.time.ZoneId
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class MainActivity : Activity() {
    private val selected = mutableListOf<Uri>()
    private val selectedRevisions = mutableMapOf<Uri, String>()
    private lateinit var status: TextView
    private val deviceId by lazy {
        val preferences = getSharedPreferences("phone_media", MODE_PRIVATE)
        preferences.getString("device_id", null) ?: UUID.randomUUID().toString().also {
            preferences.edit().putString("device_id", it).apply()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(36, 48, 36, 36)
            gravity = Gravity.CENTER_HORIZONTAL
        }
        status = TextView(this).apply {
            text = "Choose photos and videos, then save a preview bundle. Originals stay on your phone."
            textSize = 18f
        }
        panel.addView(status)
        panel.addView(Button(this).apply {
            text = "Choose photos and videos"
            setOnClickListener {
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("image/*", "video/*"))
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                }
                startActivityForResult(intent, 1)
            }
        })
        val address = EditText(this).apply { hint = "Laptop address, for example 192.168.1.2:8766" }
        val fingerprint = EditText(this).apply { hint = "Certificate SHA-256 from laptop" }
        val code = EditText(this).apply {
            hint = "One-time code from laptop"
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        panel.addView(address)
        panel.addView(fingerprint)
        panel.addView(code)
        panel.addView(Button(this).apply {
            text = "Send selected previews to laptop"
            setOnClickListener {
                if (selected.isEmpty()) { status.text = "Choose media first."; return@setOnClickListener }
                val host = address.text.toString().trim()
                val pin = fingerprint.text.toString().trim().lowercase()
                val token = code.text.toString().trim()
                if (!host.matches(Regex("[0-9.]+:[0-9]{1,5}")) ||
                    !pin.matches(Regex("[a-f0-9]{64}")) || token.length < 32) {
                    status.text = "Enter the address, fingerprint and one-time code from the laptop."
                    return@setOnClickListener
                }
                val inputs = selected.toList()
                status.text = "Preparing selected previews…"
                Thread {
                    val tmp = java.io.File.createTempFile("phone-previews-", ".zip", cacheDir)
                    try {
                        tmp.outputStream().use { createBundle(it, inputs) }
                        sendBundle(host, pin, token, tmp)
                        runOnUiThread {
                            code.setText("")
                            status.text = "Selected previews sent to the laptop. Originals remain on the phone."
                        }
                    } catch (e: Exception) {
                        runOnUiThread { status.text = "Connection or preview transfer failed. Check the laptop session." }
                    } finally { tmp.delete() }
                }.start()
            }
        })
        panel.addView(Button(this).apply {
            text = "Save preview bundle"
            setOnClickListener {
                if (selected.isEmpty()) { status.text = "Choose media first."; return@setOnClickListener }
                startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "application/zip"
                    putExtra(Intent.EXTRA_TITLE, "phone-media-preview.zip")
                }, 2)
            }
        })
        panel.addView(Button(this).apply {
            text = "Send one selected original"
            setOnClickListener {
                if (selected.size != 1) { status.text = "Choose exactly one item."; return@setOnClickListener }
                val uri = selected.single()
                val revision = selectedRevisions[uri]
                if (revision == null) {
                    status.text = "First send a preview for this selection to establish its revision."
                    return@setOnClickListener
                }
                val host = address.text.toString().trim()
                val pin = fingerprint.text.toString().trim().lowercase()
                val token = code.text.toString().trim()
                if (!host.matches(Regex("[0-9.]+:[0-9]{1,5}")) ||
                    !pin.matches(Regex("[a-f0-9]{64}")) || token.length < 32) {
                    status.text = "Enter the new original-transfer session details."
                    return@setOnClickListener
                }
                if (checkSelfPermission(android.Manifest.permission.ACCESS_MEDIA_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                    AlertDialog.Builder(this@MainActivity)
                        .setMessage("Android requires media location permission to request original photo bytes including location metadata. Grant it only if you want to send the selected original.")
                        .setPositiveButton("Request permission") { _, _ ->
                            requestPermissions(arrayOf(android.Manifest.permission.ACCESS_MEDIA_LOCATION), 4)
                        }.setNegativeButton("Cancel", null).show()
                    return@setOnClickListener
                }
                AlertDialog.Builder(this@MainActivity)
                    .setMessage("Send the selected original to the laptop? It may contain location and other metadata.")
                    .setPositiveButton("Send original") { _, _ ->
                        status.text = "Checking and sending the selected original…"
                        Thread {
                            try {
                                sendOriginal(host, pin, token, uri, revision)
                                runOnUiThread { code.setText(""); status.text = "Selected original sent. The phone copy is unchanged." }
                            } catch (e: Exception) {
                                runOnUiThread { status.text = "Original transfer failed. The original may be unavailable or the selection may have changed." }
                            }
                        }.start()
                    }.setNegativeButton("Cancel", null).show()
            }
        })
        setContentView(ScrollView(this).apply { addView(panel) })
    }

    @Deprecated("Legacy picker works across supported Android versions")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (resultCode != RESULT_OK || data == null) return
        if (requestCode == 1) {
            selected.clear()
            selectedRevisions.clear()
            data.clipData?.let { clips -> for (i in 0 until clips.itemCount) selected.add(clips.getItemAt(i).uri) }
            if (selected.isEmpty()) data.data?.let { selected.add(it) }
            status.text = "${selected.size} items selected. Save a preview bundle when ready."
        } else if (requestCode == 2) {
            val destination = data.data ?: return
            val inputs = selected.toList()
            status.text = "Preparing previews…"
            Thread {
                try {
                    val output = contentResolver.openOutputStream(destination) ?: error("Cannot open destination")
                    output.use { createBundle(it, inputs) }
                    runOnUiThread { status.text = "Preview bundle saved. No originals were transferred." }
                } catch (e: Exception) {
                    runOnUiThread { status.text = "Unable to save the complete bundle. Try again." }
                }
            }.start()
        }
    }

    private fun openPinned(host: String, pin: String, path: String): HttpsURLConnection {
        val parts = host.split(":")
        require(parts.size == 2 && parts[1].toInt() in 1..65535)
        val address = InetAddress.getByName(parts[0])
        require(address is Inet4Address && address.isSiteLocalAddress)
        val manager = object : X509TrustManager {
            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
            override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
                throw java.security.cert.CertificateException("Client certificates are not accepted")
            }
            override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                if (chain.isEmpty()) throw java.security.cert.CertificateException("Missing server certificate")
                val actual = MessageDigest.getInstance("SHA-256").digest(chain[0].encoded)
                    .joinToString("") { "%02x".format(it.toInt() and 0xff) }
                if (!MessageDigest.isEqual(actual.toByteArray(), pin.toByteArray()))
                    throw java.security.cert.CertificateException("Certificate does not match")
            }
        }
        val context = SSLContext.getInstance("TLS").apply { init(null, arrayOf(manager), null) }
        val connection = URL("https://$host$path").openConnection() as HttpsURLConnection
        connection.sslSocketFactory = context.socketFactory
        connection.hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }
        connection.connectTimeout = 15000
        connection.readTimeout = 60000
        connection.requestMethod = "POST"
        connection.doOutput = true
        return connection
    }

    private fun sendBundle(host: String, pin: String, token: String, file: java.io.File) {
        require(file.length() in 1L..100_000_000L)
        val connection = openPinned(host, pin, "/preview-bundle")
        try {
            connection.setFixedLengthStreamingMode(file.length())
            connection.setRequestProperty("Content-Type", "application/zip")
            connection.setRequestProperty("X-Phone-Code", token)
            connection.outputStream.use { output -> file.inputStream().use { it.copyTo(output) } }
            if (connection.responseCode != 200) error("Preview transfer rejected")
            connection.inputStream.close()
        } finally { connection.disconnect() }
    }

    private fun sendOriginal(host: String, pin: String, token: String, selectedUri: Uri, revision: String) {
        fun currentRevision(): String {
            contentResolver.query(selectedUri, null, null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val modified = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
                    val size = cursor.getColumnIndex(OpenableColumns.SIZE)
                    if (modified >= 0 && size >= 0 && !cursor.isNull(modified) && !cursor.isNull(size))
                        return "${cursor.getLong(modified)}-${cursor.getLong(size)}"
                }
            }
            error("Cannot verify that the selected file is unchanged")
        }
        require(currentRevision() == revision)
        val mediaUri = if (selectedUri.authority == MediaStore.AUTHORITY) selectedUri
                       else MediaStore.getMediaUri(this, selectedUri) ?: error("Original media unavailable")
        val original = MediaStore.setRequireOriginal(mediaUri)
        val digest = MessageDigest.getInstance("SHA-256")
        var length = 0L
        contentResolver.openInputStream(original)?.use { input ->
            val buffer = ByteArray(1024 * 1024)
            while (true) {
                val n = input.read(buffer)
                if (n < 0) break
                length += n
                require(length <= 2_000_000_000L)
                digest.update(buffer, 0, n)
            }
        } ?: error("Cannot open original")
        require(length > 0)
        require(currentRevision() == revision)
        val checksum = digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
        val identity = MessageDigest.getInstance("SHA-256").digest(selectedUri.toString().toByteArray())
            .joinToString("") { "%02x".format(it.toInt() and 0xff) }
        val connection = openPinned(host, pin, "/original")
        try {
            connection.setFixedLengthStreamingMode(length)
            connection.setRequestProperty("X-Phone-Code", token)
            connection.setRequestProperty("X-Device", deviceId)
            connection.setRequestProperty("X-Volume", "selection")
            connection.setRequestProperty("X-Media-Id", identity)
            connection.setRequestProperty("X-Revision", revision)
            connection.setRequestProperty("X-Original-SHA256", checksum)
            connection.outputStream.use { output ->
                contentResolver.openInputStream(original)?.use { input -> input.copyTo(output) }
                    ?: error("Cannot reopen original")
            }
            if (connection.responseCode != 200) error("Original transfer rejected")
            connection.inputStream.close()
        } finally { connection.disconnect() }
    }

    private fun createBundle(output: OutputStream, inputs: List<Uri>) {
        val items = JSONArray()
        ZipOutputStream(output).use { zip ->
            inputs.forEachIndexed { index, uri ->
                val mime = contentResolver.getType(uri) ?: return@forEachIndexed
                val info = contentResolver.query(uri, null, null, null, null)
                var name = "item-$index"
                var size = 0L
                var modified: Long? = null
                var taken: Long? = null
                var folder = "Selected"
                info?.use {
                    if (it.moveToFirst()) {
                        val nameColumn = it.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        val sizeColumn = it.getColumnIndex(OpenableColumns.SIZE)
                        val modifiedColumn = it.getColumnIndex(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
                        val takenColumn = it.getColumnIndex(MediaStore.MediaColumns.DATE_TAKEN)
                        val pathColumn = it.getColumnIndex(MediaStore.MediaColumns.RELATIVE_PATH)
                        if (nameColumn >= 0) name = it.getString(nameColumn) ?: name
                        if (sizeColumn >= 0 && !it.isNull(sizeColumn)) size = it.getLong(sizeColumn)
                        if (modifiedColumn >= 0 && !it.isNull(modifiedColumn)) modified = it.getLong(modifiedColumn)
                        if (takenColumn >= 0 && !it.isNull(takenColumn)) taken = it.getLong(takenColumn)
                        if (pathColumn >= 0 && !it.isNull(pathColumn)) {
                            val relative = (it.getString(pathColumn) ?: "").trim('/').lowercase()
                            folder = if (relative == "dcim/camera") "Camera" else "Other"
                        }
                    }
                }
                val assetId = MessageDigest.getInstance("SHA-256").digest(uri.toString().toByteArray())
                    .joinToString("") { "%02x".format(it.toInt() and 0xff) }
                val revision = modified?.let { "$it-$size" } ?: UUID.randomUUID().toString()
                selectedRevisions[uri] = revision
                val capture = taken?.takeIf { it > 0 }?.let {
                    Instant.ofEpochMilli(it).atZone(ZoneId.systemDefault()).toLocalDate().toString()
                }
                val item = JSONObject().put("id", assetId).put("revision", revision)
                    .put("folder", folder).put("name", name).put("size", size)
                    .put("mime", mime).put("captured", capture ?: JSONObject.NULL)
                val frames = JSONArray()
                if (mime.startsWith("image/")) {
                    val bitmap = contentResolver.loadThumbnail(uri, android.util.Size(768, 768), null)
                    writeFrame(zip, bitmap, "previews/$index.jpg")
                    frames.put(JSONObject().put("path", "previews/$index.jpg").put("time", 0))
                } else if (mime.startsWith("video/")) {
                    val retriever = MediaMetadataRetriever()
                    try {
                        retriever.setDataSource(this, uri)
                        val duration = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: 0L
                        item.put("duration_seconds", duration / 1000.0)
                        var ms = 0L
                        var frame = 0
                        while (ms < duration && frame < 120) {
                            val bitmap = retriever.getScaledFrameAtTime(ms * 1000, MediaMetadataRetriever.OPTION_CLOSEST, 432, 768)
                            if (bitmap != null) {
                                val path = "previews/$index-$frame.jpg"
                                writeFrame(zip, bitmap, path)
                                frames.put(JSONObject().put("path", path).put("time", ms / 1000.0))
                            }
                            ms += 5000
                            frame++
                        }
                        item.put("sampling_limited", ms < duration)
                    } finally { retriever.release() }
                } else return@forEachIndexed
                item.put("frames", frames)
                items.put(item)
            }
            val manifest = JSONObject().put("device", deviceId).put("volume", "selection")
                .put("scan_id", UUID.randomUUID().toString()).put("items", items)
            zip.putNextEntry(ZipEntry("manifest.json"))
            zip.write(manifest.toString().toByteArray(Charsets.UTF_8))
            zip.closeEntry()
        }
    }

    private fun writeFrame(zip: ZipOutputStream, bitmap: Bitmap, path: String) {
        val buffer = ByteArrayOutputStream()
        bitmap.compress(Bitmap.CompressFormat.JPEG, 80, buffer)
        bitmap.recycle()
        zip.putNextEntry(ZipEntry(path))
        zip.write(buffer.toByteArray())
        zip.closeEntry()
    }
}
