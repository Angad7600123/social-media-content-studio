package studio.phonemedia

import android.content.ContentUris
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.util.UUID

object CameraScanner {
    data class Checkpoint(val version: String, val stamps: List<ScanStamp>)
    data class Scope(val ids: Map<String, Long>, val complete: Boolean)
    private val checkpointLock = Any()
    fun deviceId(context: Context): String {
        val preferences = context.getSharedPreferences("phone_media", Context.MODE_PRIVATE)
        return preferences.getString("device_id", null) ?: UUID.randomUUID().toString().also {
            check(preferences.edit().putString("device_id", it).commit())
        }
    }
    fun hasAccess(context: Context): Boolean {
        if (Build.VERSION.SDK_INT >= 34 &&
            context.checkSelfPermission("android.permission.READ_MEDIA_VISUAL_USER_SELECTED") == PackageManager.PERMISSION_GRANTED) return true
        if (Build.VERSION.SDK_INT >= 33)
            return context.checkSelfPermission(android.Manifest.permission.READ_MEDIA_IMAGES) == PackageManager.PERMISSION_GRANTED &&
                context.checkSelfPermission(android.Manifest.permission.READ_MEDIA_VIDEO) == PackageManager.PERMISSION_GRANTED
        return context.checkSelfPermission(android.Manifest.permission.READ_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED
    }

    private fun cameraSelection(): String {
        var selection = "(${MediaStore.Files.FileColumns.MEDIA_TYPE}=? OR ${MediaStore.Files.FileColumns.MEDIA_TYPE}=?) AND ${MediaStore.MediaColumns.RELATIVE_PATH}=? AND ${MediaStore.MediaColumns.IS_PENDING}=0"
        if (Build.VERSION.SDK_INT >= 30) selection += " AND ${MediaStore.MediaColumns.IS_TRASHED}=0"
        return selection
    }

    private fun cameraArgs(): Array<String> = arrayOf(MediaStore.Files.FileColumns.MEDIA_TYPE_IMAGE.toString(),
        MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO.toString(), "DCIM/Camera/")

    fun scope(context: Context): Scope {
        if (!hasAccess(context)) return Scope(emptyMap(), true)
        val ids = linkedMapOf<String, Long>()
        var complete = true
        val collection = MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        context.contentResolver.query(collection, arrayOf(MediaStore.Files.FileColumns._ID),
            cameraSelection(), cameraArgs(), null)?.use { cursor ->
            val column = cursor.getColumnIndexOrThrow(MediaStore.Files.FileColumns._ID)
            while (cursor.moveToNext()) {
                if (ids.size >= 20000) { complete = false; break }
                val id = cursor.getLong(column)
                ids[MediaIdentity.primaryAssetId(id)] = id
            }
        } ?: error("Camera access unavailable")
        return Scope(ids, complete)
    }

    fun commit(context: Context, checkpoint: Checkpoint) {
        synchronized(checkpointLock) {
            val preferences = context.getSharedPreferences("phone_media", Context.MODE_PRIVATE)
            check(MediaStore.getVersion(context) == checkpoint.version)
            ScanIndex(context).use { it.mark(checkpoint.version, checkpoint.stamps) }
            check(preferences.edit().putLong("camera_last_commit_ms", System.currentTimeMillis()).commit())
        }
    }

    fun find(context: Context): Pair<List<Uri>, Checkpoint?> {
        val version = MediaStore.getVersion(context)
        val processed = synchronized(checkpointLock) { ScanIndex(context).use { it.snapshot(version) } }
        val collection = MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val projection = mutableListOf(MediaStore.Files.FileColumns._ID, MediaStore.MediaColumns.DATE_MODIFIED,
                                       MediaStore.MediaColumns.SIZE)
        if (Build.VERSION.SDK_INT >= 30) projection.add(MediaStore.MediaColumns.GENERATION_MODIFIED)
        val sort = "${MediaStore.MediaColumns.DATE_MODIFIED} DESC, ${MediaStore.Files.FileColumns._ID} DESC"
        val items = mutableListOf<Uri>()
        val stamps = mutableListOf<ScanStamp>()
        context.contentResolver.query(collection, projection.toTypedArray(), cameraSelection(), cameraArgs(), sort)?.use { cursor ->
            val idColumn = cursor.getColumnIndexOrThrow(MediaStore.Files.FileColumns._ID)
            val timeColumn = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.DATE_MODIFIED)
            val sizeColumn = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.SIZE)
            val generationColumn = if (Build.VERSION.SDK_INT >= 30)
                cursor.getColumnIndex(MediaStore.MediaColumns.GENERATION_MODIFIED) else -1
            while (cursor.moveToNext() && items.size < 50) {
                val id = cursor.getLong(idColumn)
                val modified = cursor.getLong(timeColumn)
                val generation = if (generationColumn >= 0 && !cursor.isNull(generationColumn)) cursor.getLong(generationColumn) else -1
                val size = if (!cursor.isNull(sizeColumn)) cursor.getLong(sizeColumn) else -1
                val stamp = ScanStamp(id, modified, generation, size)
                if (processed[id] == stamp) continue
                items.add(ContentUris.withAppendedId(collection, id))
                stamps.add(stamp)
            }
        } ?: error("Camera access unavailable")
        return Pair(items, if (stamps.isEmpty()) null else Checkpoint(version, stamps))
    }
}

class CameraCountWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        if (!CameraScanner.hasAccess(applicationContext)) return Result.failure()
        val connectivity = applicationContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val capabilities = connectivity.getNetworkCapabilities(connectivity.activeNetwork)
        if (capabilities == null || !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI))
            return Result.retry()
        return try {
            val count = CameraScanner.find(applicationContext).first.size
            applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
                .putInt("camera_pending_count", count)
                .putLong("camera_last_count_ms", System.currentTimeMillis()).apply()
            Result.success()
        } catch (e: Exception) {
            Result.retry()
        }
    }
}

class CameraSyncWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result {
        val connectivity = applicationContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val capabilities = connectivity.getNetworkCapabilities(connectivity.activeNetwork)
        if (capabilities == null || !capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI))
            return Result.retry()
        val cache = applicationContext.cacheDir
        if (cache.usableSpace < 250_000_000L) return Result.retry()
        cache.listFiles()?.forEach {
            if (it.name.startsWith("phone-preview-sync-") && it.name.endsWith(".zip") &&
                it.canonicalFile.parentFile == cache.canonicalFile &&
                System.currentTimeMillis() - it.lastModified() > 24 * 60 * 60 * 1000L) it.delete()
        }
        val temp = java.io.File.createTempFile("phone-preview-sync-", ".zip", cache)
        return try {
            if (PairingStore.load(applicationContext) == null) return Result.failure()
            if (isStopped) return Result.failure()
            val scope = CameraScanner.scope(applicationContext)
            if (isStopped) return Result.failure()
            val refresh = PairedClient.reconcile(applicationContext, scope.ids.keys, scope.complete)
            ScanIndex(applicationContext).use { index ->
                index.unmark(refresh.mapNotNull { scope.ids[it] })
            }
            applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
                .putBoolean("camera_scope_complete", scope.complete).apply()
            if (!CameraScanner.hasAccess(applicationContext)) return Result.success()
            val (items, checkpoint) = CameraScanner.find(applicationContext)
            if (items.isEmpty() || checkpoint == null) return Result.success()
            val writer = PreviewBundleWriter(applicationContext, CameraScanner.deviceId(applicationContext))
            temp.outputStream().use { writer.createBundle(it, items) { isStopped } }
            if (isStopped) return Result.failure()
            PairedClient.send(applicationContext, temp) { isStopped }
            if (isStopped) return Result.failure()
            CameraScanner.commit(applicationContext, checkpoint)
            applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
                .putInt("camera_pending_count", 0)
                .putLong("camera_last_sync_ms", System.currentTimeMillis()).apply()
            Result.success()
        } catch (e: Exception) {
            Result.retry()
        } finally { temp.delete() }
    }
}
