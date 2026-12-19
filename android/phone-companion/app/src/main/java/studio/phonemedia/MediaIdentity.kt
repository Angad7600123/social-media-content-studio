package studio.phonemedia

import android.content.ContentUris
import android.content.Context
import android.net.Uri
import android.provider.MediaStore
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import android.os.Build
import java.security.MessageDigest

object MediaIdentity {
    data class Resolution(val assetId: String, val primary: Boolean)
    fun primaryAssetId(id: Long): String = digest("mediastore:${MediaStore.VOLUME_EXTERNAL_PRIMARY}:$id")

    private fun digest(value: String): String =
        MessageDigest.getInstance("SHA-256").digest(value.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it.toInt() and 0xff) }

    fun mediaUri(context: Context, uri: Uri): Uri? = try {
        if (uri.authority == MediaStore.AUTHORITY) uri else MediaStore.getMediaUri(context, uri)
    } catch (e: Exception) { null }

    fun resolve(context: Context, uri: Uri): Resolution {
        return try {
            val media = mediaUri(context, uri) ?: error("Media URI unavailable")
            val id = ContentUris.parseId(media)
            var volume = MediaStore.getVolumeName(media)
            if (volume == MediaStore.VOLUME_EXTERNAL) {
                val volumes = MediaStore.getExternalVolumeNames(context)
                if (volumes.size != 1) error("Ambiguous media volume")
                volume = volumes.first()
            }
            Resolution(digest("mediastore:$volume:$id"), volume == MediaStore.VOLUME_EXTERNAL_PRIMARY)
        } catch (e: Exception) {
            Resolution(digest("selection:$uri"), false)
        }
    }

    fun assetId(context: Context, uri: Uri): String = resolve(context, uri).assetId

    fun revision(context: Context, uri: Uri): String? {
        return try {
            context.contentResolver.query(mediaUri(context, uri) ?: uri, null, null, null, null)?.use { cursor ->
                if (!cursor.moveToFirst()) return null
                val size = cursor.getColumnIndex(OpenableColumns.SIZE)
                if (size < 0 || cursor.isNull(size)) return null
                val generation = if (Build.VERSION.SDK_INT >= 30)
                    cursor.getColumnIndex(MediaStore.MediaColumns.GENERATION_MODIFIED) else -1
                if (generation >= 0 && !cursor.isNull(generation))
                    return "g${cursor.getLong(generation)}-${cursor.getLong(size)}"
                val modified = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
                if (modified >= 0 && !cursor.isNull(modified))
                    return "${cursor.getLong(modified)}-${cursor.getLong(size)}"
                val mediaModified = cursor.getColumnIndex(MediaStore.MediaColumns.DATE_MODIFIED)
                if (mediaModified >= 0 && !cursor.isNull(mediaModified))
                    return "${cursor.getLong(mediaModified) * 1000}-${cursor.getLong(size)}"
            }
            null
        } catch (e: Exception) { null }
    }
}
