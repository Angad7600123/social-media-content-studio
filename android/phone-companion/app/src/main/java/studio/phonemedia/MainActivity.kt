package studio.phonemedia

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.UUID
import java.security.MessageDigest
import java.time.Instant
import java.time.ZoneId
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class MainActivity : Activity() {
    private val selected = mutableListOf<Uri>()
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
        setContentView(panel)
    }

    @Deprecated("Legacy picker works across supported Android versions")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (resultCode != RESULT_OK || data == null) return
        if (requestCode == 1) {
            selected.clear()
            data.clipData?.let { clips -> for (i in 0 until clips.itemCount) selected.add(clips.getItemAt(i).uri) }
            if (selected.isEmpty()) data.data?.let { selected.add(it) }
            status.text = "${selected.size} items selected. Save a preview bundle when ready."
        } else if (requestCode == 2) {
            val destination = data.data ?: return
            val inputs = selected.toList()
            status.text = "Preparing previews…"
            Thread {
                try {
                    createBundle(destination, inputs)
                    runOnUiThread { status.text = "Preview bundle saved. No originals were transferred." }
                } catch (e: Exception) {
                    runOnUiThread { status.text = "Unable to save the complete bundle. Try again." }
                }
            }.start()
        }
    }

    private fun createBundle(destination: Uri, inputs: List<Uri>) {
        val items = JSONArray()
        val output = contentResolver.openOutputStream(destination) ?: error("Cannot open destination")
        ZipOutputStream(output).use { zip ->
            inputs.forEachIndexed { index, uri ->
                val mime = contentResolver.getType(uri) ?: return@forEachIndexed
                val info = contentResolver.query(uri, null, null, null, null)
                var name = "item-$index"
                var size = 0L
                var modified: Long? = null
                var taken: Long? = null
                info?.use {
                    if (it.moveToFirst()) {
                        val nameColumn = it.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        val sizeColumn = it.getColumnIndex(OpenableColumns.SIZE)
                        val modifiedColumn = it.getColumnIndex(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
                        val takenColumn = it.getColumnIndex(MediaStore.MediaColumns.DATE_TAKEN)
                        if (nameColumn >= 0) name = it.getString(nameColumn) ?: name
                        if (sizeColumn >= 0 && !it.isNull(sizeColumn)) size = it.getLong(sizeColumn)
                        if (modifiedColumn >= 0 && !it.isNull(modifiedColumn)) modified = it.getLong(modifiedColumn)
                        if (takenColumn >= 0 && !it.isNull(takenColumn)) taken = it.getLong(takenColumn)
                    }
                }
                val assetId = MessageDigest.getInstance("SHA-256").digest(uri.toString().toByteArray())
                    .joinToString("") { "%02x".format(it.toInt() and 0xff) }
                val revision = modified?.let { "$it-$size" } ?: UUID.randomUUID().toString()
                val capture = taken?.takeIf { it > 0 }?.let {
                    Instant.ofEpochMilli(it).atZone(ZoneId.systemDefault()).toLocalDate().toString()
                }
                val item = JSONObject().put("id", assetId).put("revision", revision)
                    .put("folder", "Selected").put("name", name).put("size", size)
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
