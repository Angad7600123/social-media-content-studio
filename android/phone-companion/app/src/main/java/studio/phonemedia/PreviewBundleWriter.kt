package studio.phonemedia

import android.content.Context
import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Build
import android.provider.OpenableColumns
import android.provider.DocumentsContract
import android.provider.MediaStore
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.io.FilterOutputStream
import java.security.MessageDigest
import java.time.Instant
import java.time.ZoneId
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class PreviewBundleWriter(private val context: Context, private val deviceId: String) {
    val selectedRevisions = mutableMapOf<Uri, String>()
    var sentCount = 0
        private set
    var skippedCount = 0
        private set
    private val contentResolver get() = context.contentResolver

    fun createBundle(output: OutputStream, inputs: List<Uri>, allowedFolders: Set<String>? = null,
                     allowPartial: Boolean = false, stopped: () -> Boolean = { false }) {
        sentCount = 0
        skippedCount = 0
        require(inputs.isNotEmpty() && inputs.size <= 50)
        val frameBudget = (4000 / inputs.size).coerceIn(2, 120)
        val limited = object : FilterOutputStream(output) {
            private var written = 0L
            override fun write(value: Int) {
                check(++written <= 100_000_000L)
                out.write(value)
            }
            override fun write(buffer: ByteArray, offset: Int, length: Int) {
                written += length
                check(written <= 100_000_000L)
                out.write(buffer, offset, length)
            }
        }
        val items = JSONArray()
        ZipOutputStream(limited).use { zip ->
            inputs.forEachIndexed { index, uri ->
                if (stopped()) error("Preview generation stopped")
                try {
                    val mime = contentResolver.getType(uri) ?: error("Media type unavailable")
                    val info = contentResolver.query(MediaIdentity.mediaUri(context, uri) ?: uri, null, null, null, null)
                    var name = "item-$index"
                    var size = 0L
                    var modified: Long? = null
                    var generation: Long? = null
                    var taken: Long? = null
                    var folder = "Selected"
                    info?.use {
                        if (it.moveToFirst()) {
                            val nameColumn = it.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                            val sizeColumn = it.getColumnIndex(OpenableColumns.SIZE)
                            val modifiedColumn = it.getColumnIndex(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
                            val mediaModifiedColumn = it.getColumnIndex(MediaStore.MediaColumns.DATE_MODIFIED)
                            val generationColumn = if (Build.VERSION.SDK_INT >= 30)
                                it.getColumnIndex(MediaStore.MediaColumns.GENERATION_MODIFIED) else -1
                            val takenColumn = it.getColumnIndex(MediaStore.MediaColumns.DATE_TAKEN)
                            val pathColumn = it.getColumnIndex(MediaStore.MediaColumns.RELATIVE_PATH)
                            if (nameColumn >= 0) name = it.getString(nameColumn) ?: name
                            if (sizeColumn >= 0 && !it.isNull(sizeColumn)) size = it.getLong(sizeColumn)
                            if (modifiedColumn >= 0 && !it.isNull(modifiedColumn)) modified = it.getLong(modifiedColumn)
                            else if (mediaModifiedColumn >= 0 && !it.isNull(mediaModifiedColumn)) modified = it.getLong(mediaModifiedColumn) * 1000
                            if (generationColumn >= 0 && !it.isNull(generationColumn)) generation = it.getLong(generationColumn)
                            if (takenColumn >= 0 && !it.isNull(takenColumn)) taken = it.getLong(takenColumn)
                            if (pathColumn >= 0 && !it.isNull(pathColumn)) {
                                folder = CameraScanner.folderForPath(it.getString(pathColumn) ?: "")
                            }
                        }
                    }
                    val identity = MediaIdentity.resolve(context, uri)
                    if (folder == "Camera" && !identity.primary) folder = "Selected"
                    if (allowedFolders != null) check(folder in allowedFolders)
                    val assetId = identity.assetId
                    val revision = generation?.let { "g$it-$size" }
                        ?: modified?.let { "$it-$size" } ?: UUID.randomUUID().toString()
                    val capture = taken?.takeIf { it > 0 }?.let {
                        Instant.ofEpochMilli(it).atZone(ZoneId.systemDefault()).toLocalDate().toString()
                    }
                    val item = JSONObject().put("id", assetId).put("revision", revision)
                        .put("folder", folder).put("name", name).put("size", size)
                        .put("mime", mime).put("captured", capture ?: JSONObject.NULL)
                        .put("captured_at_ms", taken ?: JSONObject.NULL)
                    val frames = JSONArray()
                    val pendingEntries = mutableListOf<Pair<String, ByteArray>>()
                    if (mime.startsWith("image/")) {
                        val bitmap = contentResolver.loadThumbnail(uri, android.util.Size(768, 768), null)
                        pendingEntries.add("previews/$index.jpg" to encodeFrame(bitmap))
                        frames.put(JSONObject().put("path", "previews/$index.jpg").put("time", 0))
                    } else if (mime.startsWith("video/")) {
                        val retriever = MediaMetadataRetriever()
                        try {
                            retriever.setDataSource(context, uri)
                            val duration = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: 0L
                            item.put("duration_seconds", duration / 1000.0)
                            val rawWidth = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)?.toIntOrNull() ?: 432
                            val rawHeight = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)?.toIntOrNull() ?: 768
                            val rotation = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION)?.toIntOrNull() ?: 0
                            val width = if (rotation == 90 || rotation == 270) rawHeight else rawWidth
                            val height = if (rotation == 90 || rotation == 270) rawWidth else rawHeight
                            val scale = minOf(1.0, 768.0 / maxOf(width, height).coerceAtLeast(1))
                            val targetWidth = (width * scale).toInt().coerceAtLeast(1)
                            val targetHeight = (height * scale).toInt().coerceAtLeast(1)
                            var ms = 0L
                            var frame = 0
                            while (ms < duration && frame < frameBudget - 1) {
                                if (stopped()) error("Preview generation stopped")
                                val bitmap = retriever.getScaledFrameAtTime(ms * 1000, MediaMetadataRetriever.OPTION_CLOSEST, targetWidth, targetHeight)
                                if (bitmap != null) {
                                    val path = "previews/$index-$frame.jpg"
                                    pendingEntries.add(path to encodeFrame(bitmap))
                                    frames.put(JSONObject().put("path", path).put("time", ms / 1000.0))
                                }
                                ms += 5000
                                frame++
                            }
                            val limitedFlag = ms < duration
                            if (duration > 1 && (frames.length() == 0 || frames.getJSONObject(frames.length() - 1).getDouble("time") < (duration - 1) / 1000.0)) {
                                if (stopped()) error("Preview generation stopped")
                                val endMs = duration - 1
                                val bitmap = retriever.getScaledFrameAtTime(endMs * 1000, MediaMetadataRetriever.OPTION_CLOSEST, targetWidth, targetHeight)
                                if (bitmap != null) {
                                    val path = "previews/$index-end.jpg"
                                    pendingEntries.add(path to encodeFrame(bitmap))
                                    frames.put(JSONObject().put("path", path).put("time", endMs / 1000.0))
                                }
                            }
                            item.put("sampling_limited", limitedFlag)
                        } finally { retriever.release() }
                    } else error("Unsupported media type")
                    if (frames.length() == 0) error("Preview unavailable")
                    // Only write bytes into ZIP once the entire item succeeded
                    for ((entryPath, bytes) in pendingEntries) {
                        zip.putNextEntry(ZipEntry(entryPath))
                        zip.write(bytes)
                        zip.closeEntry()
                    }
                    selectedRevisions[uri] = revision
                    item.put("frames", frames)
                    items.put(item)
                    sentCount += 1
                } catch (e: Exception) {
                    if (stopped() || !allowPartial) throw e
                    skippedCount += 1
                }
            }
            if (sentCount > 0) {
                val manifest = JSONObject().put("device", deviceId).put("volume", "selection")
                    .put("scan_id", UUID.randomUUID().toString()).put("items", items)
                zip.putNextEntry(ZipEntry("manifest.json"))
                zip.write(manifest.toString().toByteArray(Charsets.UTF_8))
                zip.closeEntry()
            }
        }
    }

    private fun encodeFrame(bitmap: Bitmap): ByteArray {
        val buffer = ByteArrayOutputStream()
        bitmap.compress(Bitmap.CompressFormat.JPEG, 80, buffer)
        bitmap.recycle()
        return buffer.toByteArray()
    }
}
