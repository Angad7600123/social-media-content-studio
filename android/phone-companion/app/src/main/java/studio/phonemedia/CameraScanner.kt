package studio.phonemedia

import android.content.ContentUris
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import androidx.work.Worker
import androidx.work.WorkerParameters
import androidx.work.WorkManager
import androidx.work.OneTimeWorkRequest
import androidx.work.ExistingWorkPolicy
import androidx.work.Constraints
import androidx.work.NetworkType
import androidx.work.Data
import androidx.work.BackoffPolicy
import java.util.concurrent.TimeUnit
import java.util.UUID
import java.security.MessageDigest

object CameraScanner {
    data class Checkpoint(val version: String, val stamps: List<ScanStamp>)
    data class Scope(val ids: Map<String, Long>, val complete: Boolean)
    private val checkpointLock = Any()
    val allowedFolders = setOf("Camera", "Screenshots", "Downloads", "Messaging", "Other")

    fun allowMobileData(context: Context): Boolean =
        context.getSharedPreferences("phone_media", Context.MODE_PRIVATE).getBoolean("allow_mobile_data", true)

    fun setAllowMobileData(context: Context, allow: Boolean) {
        context.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
            .putBoolean("allow_mobile_data", allow).apply()
    }

    fun autoSyncNew(context: Context): Boolean =
        context.getSharedPreferences("phone_media", Context.MODE_PRIVATE).getBoolean("auto_sync_new", true)

    fun setAutoSyncNew(context: Context, enabled: Boolean) {
        context.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
            .putBoolean("auto_sync_new", enabled).apply()
    }

    fun networkLabel(context: Context): String {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val net = cm.activeNetwork ?: return "Offline"
        val caps = cm.getNetworkCapabilities(net) ?: return "Offline"
        val vpn = caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
        val suffix = if (vpn) " + Tailscale" else ""
        return when {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "Wi-Fi$suffix"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "Mobile data$suffix"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "Ethernet$suffix"
            vpn -> "VPN / Tailscale"
            else -> "Connected"
        }
    }

    fun isNetworkAllowed(context: Context): Boolean {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val net = cm.activeNetwork ?: return false
        val caps = cm.getNetworkCapabilities(net) ?: return false
        if (allowMobileData(context)) {
            return caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) ||
                caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
        }
        return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
    }

    fun workConstraints(context: Context): Constraints {
        val type = if (allowMobileData(context)) NetworkType.CONNECTED else NetworkType.UNMETERED
        return Constraints.Builder()
            .setRequiresCharging(false)
            .setRequiredNetworkType(type)
            .build()
    }
    fun folderForPath(path: String): String {
        val relative = path.trim('/').lowercase()
        return when {
            relative == "dcim/camera" -> "Camera"
            relative.split('/').any { it == "screenshots" } -> "Screenshots"
            relative.split('/').any { it == "download" || it == "downloads" } -> "Downloads"
            relative.split('/').any { it.contains("whatsapp") || it == "telegram" } -> "Messaging"
            else -> "Other"
        }
    }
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
            return context.checkSelfPermission(android.Manifest.permission.READ_MEDIA_IMAGES) == PackageManager.PERMISSION_GRANTED ||
                context.checkSelfPermission(android.Manifest.permission.READ_MEDIA_VIDEO) == PackageManager.PERMISSION_GRANTED
        return context.checkSelfPermission(android.Manifest.permission.READ_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED
    }

    private fun cameraSelection(allFolders: Boolean = false): String {
        var selection = "(${MediaStore.Files.FileColumns.MEDIA_TYPE}=? OR ${MediaStore.Files.FileColumns.MEDIA_TYPE}=?) AND ${MediaStore.MediaColumns.IS_PENDING}=0"
        if (!allFolders) selection += " AND ${MediaStore.MediaColumns.RELATIVE_PATH}=?"
        if (Build.VERSION.SDK_INT >= 30) selection += " AND ${MediaStore.MediaColumns.IS_TRASHED}=0"
        return selection
    }

    private fun cameraArgs(allFolders: Boolean = false): Array<String> {
        val types = arrayOf(MediaStore.Files.FileColumns.MEDIA_TYPE_IMAGE.toString(),
            MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO.toString())
        return if (allFolders) types else types + "DCIM/Camera/"
    }

    fun findRequestedPreview(context: Context, assetId: String, revision: String, size: Long): Uri? {
        require(assetId.matches(Regex("[a-f0-9]{64}")) && revision.isNotEmpty() && revision.length <= 200 && size in 1..2_000_000_000L)
        val collection = MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        var selection = "${MediaStore.MediaColumns.SIZE}=? AND (${MediaStore.Files.FileColumns.MEDIA_TYPE}=? OR ${MediaStore.Files.FileColumns.MEDIA_TYPE}=?) AND ${MediaStore.MediaColumns.IS_PENDING}=0"
        if (Build.VERSION.SDK_INT >= 30) selection += " AND ${MediaStore.MediaColumns.IS_TRASHED}=0"
        val args = arrayOf(size.toString(), MediaStore.Files.FileColumns.MEDIA_TYPE_IMAGE.toString(), MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO.toString())
        return context.contentResolver.query(collection, arrayOf(MediaStore.Files.FileColumns._ID, MediaStore.Files.FileColumns.MEDIA_TYPE), selection, args, null)?.use { cursor ->
            val idColumn = cursor.getColumnIndexOrThrow(MediaStore.Files.FileColumns._ID)
            val typeColumn = cursor.getColumnIndexOrThrow(MediaStore.Files.FileColumns.MEDIA_TYPE)
            var checked = 0
            while (cursor.moveToNext()) {
                if (++checked > 1000) error("Too many matching files")
                val id = cursor.getLong(idColumn)
                if (MediaIdentity.primaryAssetId(id) != assetId) continue
                val typedCollection = when (cursor.getInt(typeColumn)) {
                    MediaStore.Files.FileColumns.MEDIA_TYPE_IMAGE -> MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                    MediaStore.Files.FileColumns.MEDIA_TYPE_VIDEO -> MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
                    else -> continue
                }
                val uri = ContentUris.withAppendedId(typedCollection, id)
                return@use if (MediaIdentity.revision(context, uri) == revision) uri else null
            }
            null
        }
    }

    fun currentlyInFolders(context: Context, uri: Uri, folders: Set<String>): Boolean {
        return context.contentResolver.query(uri, arrayOf(MediaStore.MediaColumns.RELATIVE_PATH), null, null, null)?.use {
            if (!it.moveToFirst() || it.isNull(0)) false else folderForPath(it.getString(0)) in folders
        } ?: false
    }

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

    fun find(context: Context, allFolders: Boolean = false, folders: Set<String> = emptySet()): Pair<List<Uri>, Checkpoint?> {
        if (allFolders) require(folders.isNotEmpty() && folders.all { it in allowedFolders })
        val version = MediaStore.getVersion(context)
        val processed = synchronized(checkpointLock) { ScanIndex(context).use { it.snapshot(version) } }
        val collection = MediaStore.Files.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)
        val projection = mutableListOf(MediaStore.Files.FileColumns._ID, MediaStore.MediaColumns.DATE_MODIFIED,
                                       MediaStore.MediaColumns.SIZE, MediaStore.MediaColumns.RELATIVE_PATH)
        if (Build.VERSION.SDK_INT >= 30) projection.add(MediaStore.MediaColumns.GENERATION_MODIFIED)
        val sort = "${MediaStore.MediaColumns.DATE_MODIFIED} DESC, ${MediaStore.Files.FileColumns._ID} DESC"
        val items = mutableListOf<Uri>()
        val stamps = mutableListOf<ScanStamp>()
        context.contentResolver.query(collection, projection.toTypedArray(), cameraSelection(allFolders), cameraArgs(allFolders), sort)?.use { cursor ->
            val idColumn = cursor.getColumnIndexOrThrow(MediaStore.Files.FileColumns._ID)
            val timeColumn = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.DATE_MODIFIED)
            val sizeColumn = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.SIZE)
            val pathColumn = cursor.getColumnIndexOrThrow(MediaStore.MediaColumns.RELATIVE_PATH)
            val generationColumn = if (Build.VERSION.SDK_INT >= 30)
                cursor.getColumnIndex(MediaStore.MediaColumns.GENERATION_MODIFIED) else -1
            while (cursor.moveToNext() && items.size < 50) {
                if (allFolders && (cursor.isNull(pathColumn) || folderForPath(cursor.getString(pathColumn)) !in folders)) continue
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
        if (!CameraScanner.isNetworkAllowed(applicationContext))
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
    private fun selectedRevision(uri: Uri): String? {
        MediaIdentity.revision(applicationContext, uri)?.let { return it }
        return applicationContext.contentResolver.query(uri, null, null, null, null)?.use { cursor ->
            if (!cursor.moveToFirst()) return@use null
            val size = cursor.getColumnIndex(OpenableColumns.SIZE)
            val modified = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
            if (size < 0 || modified < 0 || cursor.isNull(size) || cursor.isNull(modified)) null
            else "${cursor.getLong(modified)}-${cursor.getLong(size)}"
        }
    }

    override fun doWork(): Result {
        val syncState = applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE)
        fun note(message: String) { syncState.edit().putString("camera_sync_status", message).apply() }
        if (!CameraScanner.isNetworkAllowed(applicationContext)) {
            note(if (CameraScanner.allowMobileData(applicationContext)) "Waiting for internet connection." else "Waiting for Wi-Fi (mobile data is off).")
            return Result.retry()
        }
        val cache = applicationContext.cacheDir
        if (cache.usableSpace < 250_000_000L) { note("Background sync needs more free phone storage."); return Result.retry() }
        cache.listFiles()?.forEach {
            if (it.name.startsWith("phone-preview-sync-") && it.name.endsWith(".zip") &&
                it.canonicalFile.parentFile == cache.canonicalFile &&
                System.currentTimeMillis() - it.lastModified() > 24 * 60 * 60 * 1000L) it.delete()
        }
        val temp = java.io.File.createTempFile("phone-preview-sync-", ".zip", cache)
        return try {
            if (PairingStore.load(applicationContext) == null) { note("Background sync needs a paired laptop."); return Result.failure() }
            if (isStopped) return Result.failure()
            val selectedValue = inputData.getString("selected_uri")
            if (selectedValue != null) {
                val uri = Uri.parse(selectedValue)
                if (uri.scheme != "content") return Result.failure()
                val revision = selectedRevision(uri) ?: run { note("The selected item is unavailable or cannot be identified."); return Result.failure() }
                val key = MessageDigest.getInstance("SHA-256")
                    .digest((selectedValue + "\n" + revision).toByteArray(Charsets.UTF_8))
                    .joinToString("") { "%02x".format(it.toInt() and 0xff) }
                val preferences = applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE)
                if (preferences.getString("selected_sync_key", null) == key) { note("Selected-item preview is up to date."); return Result.success() }
                val writer = PreviewBundleWriter(applicationContext, CameraScanner.deviceId(applicationContext))
                temp.outputStream().use { writer.createBundle(it, listOf(uri)) { isStopped } }
                if (isStopped || selectedRevision(uri) != revision) return Result.retry()
                PairedClient.send(applicationContext, temp) { isStopped }
                if (isStopped || selectedRevision(uri) != revision) return Result.retry()
                check(preferences.edit().putString("selected_sync_key", key)
                    .putLong("camera_last_sync_ms", System.currentTimeMillis()).commit())
                note("Selected-item background preview synced.")
                return Result.success()
            }
            val remoteId = inputData.getString("remote_work_id")
            if (remoteId != null && PairedClient.pendingWork(applicationContext)?.optString("id") != remoteId) return Result.success()
            if (remoteId != null && inputData.getString("remote_action") == "original_item") {
                if (applicationContext.checkSelfPermission(android.Manifest.permission.ACCESS_MEDIA_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                    note("Original request needs media-location permission; open Android app permissions.")
                    return Result.failure()
                }
                val assetId = inputData.getString("remote_asset_id") ?: return Result.failure()
                val revision = inputData.getString("remote_revision") ?: return Result.failure()
                val size = inputData.getLong("remote_size", -1)
                val uri = CameraScanner.findRequestedPreview(applicationContext, assetId, revision, size)
                    ?: run { note("Requested original is unavailable or changed."); return Result.failure() }
                PairedClient.sendRequestedOriginal(applicationContext, uri, revision, size, remoteId) { isStopped }
                note("Requested original sent to the paired laptop.")
                return Result.success()
            }
            if (remoteId != null && inputData.getString("remote_action") == "preview_item") {
                val assetId = inputData.getString("remote_asset_id") ?: return Result.failure()
                val revision = inputData.getString("remote_revision") ?: return Result.failure()
                val size = inputData.getLong("remote_size", -1)
                val uri = CameraScanner.findRequestedPreview(applicationContext, assetId, revision, size)
                    ?: run { note("Requested item is unavailable or changed."); return Result.retry() }
                val writer = PreviewBundleWriter(applicationContext, CameraScanner.deviceId(applicationContext))
                temp.outputStream().use { writer.createBundle(it, listOf(uri)) { isStopped } }
                if (isStopped || writer.selectedRevisions[uri] != revision ||
                    MediaIdentity.revision(applicationContext, uri) != revision ||
                    PairedClient.pendingWork(applicationContext)?.optString("id") != remoteId) return Result.retry()
                PairedClient.send(applicationContext, temp, remoteId) { isStopped }
                if (isStopped) return Result.failure()
                PairedClient.completeScan(applicationContext, remoteId)
                note("Requested item preview synced.")
                return Result.success()
            }
            val autoNew = inputData.getBoolean("auto_new", false)
            val allFolders = autoNew || (remoteId != null && inputData.getString("remote_action") == "scan_all")
            val folders = when {
                autoNew -> CameraScanner.allowedFolders
                allFolders -> inputData.getStringArray("remote_folders")?.toSet() ?: emptySet()
                else -> emptySet()
            }
            if (allFolders && (folders.isEmpty() || folders.any { it !in CameraScanner.allowedFolders })) return Result.failure()
            if (!allFolders) {
                val scope = CameraScanner.scope(applicationContext)
                if (isStopped) return Result.failure()
                val refresh = PairedClient.reconcile(applicationContext, scope.ids.keys, scope.complete)
                ScanIndex(applicationContext).use { index ->
                    index.unmark(refresh.mapNotNull { scope.ids[it] })
                }
                applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
                    .putBoolean("camera_scope_complete", scope.complete).apply()
            }
            if (!CameraScanner.hasAccess(applicationContext)) { note("Camera access is unavailable. Choose access in the app."); return if (remoteId == null) Result.success() else Result.retry() }
            val (items, checkpoint) = CameraScanner.find(applicationContext, allFolders, folders)
            if (items.isEmpty() || checkpoint == null) {
                if (remoteId != null) PairedClient.completeScan(applicationContext, remoteId)
                note(if (allFolders) "No new permitted gallery items found." else "No new permitted Camera items found."); return Result.success()
            }
            val writer = PreviewBundleWriter(applicationContext, CameraScanner.deviceId(applicationContext))
            temp.outputStream().use { writer.createBundle(it, items, if (allFolders) folders else null) { isStopped } }
            if (isStopped) return Result.failure()
            if (allFolders && items.any { !CameraScanner.currentlyInFolders(applicationContext, it, folders) ||
                    MediaIdentity.revision(applicationContext, it) != writer.selectedRevisions[it] }) return Result.retry()
            if (remoteId != null && PairedClient.pendingWork(applicationContext)?.optString("id") != remoteId) return Result.success()
            PairedClient.send(applicationContext, temp, remoteId) { isStopped }
            if (isStopped) return Result.failure()
            CameraScanner.commit(applicationContext, checkpoint)
            applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
                .putInt("camera_pending_count", 0)
                .putLong("camera_last_sync_ms", System.currentTimeMillis()).apply()
            if (remoteId != null && CameraScanner.find(applicationContext, allFolders, folders).first.isNotEmpty()) {
                note(if (allFolders) "Gallery preview batch synced; more items are pending." else "Camera preview batch synced; more items are pending.")
                return Result.retry()
            }
            if (remoteId != null) PairedClient.completeScan(applicationContext, remoteId)
            note(if (allFolders) "Gallery preview request completed." else "Camera background previews synced.")
            Result.success()
        } catch (e: Exception) {
            note("Sync could not finish. Check the laptop receiver and Tailscale; will retry.")
            Result.retry()
        } finally { temp.delete() }
    }
}

class RemotePollWorker(context: Context, params: WorkerParameters) : Worker(context, params) {
    override fun doWork(): Result { return try {
        val work = PairedClient.pendingWork(applicationContext)
        applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
            .putString("remote_poll_status", if (work == null) "No laptop requests pending." else "Laptop request received.").apply()
        if (work == null) {
            if (CameraScanner.autoSyncNew(applicationContext) &&
                CameraScanner.hasAccess(applicationContext) &&
                CameraScanner.isNetworkAllowed(applicationContext)
            ) {
                val (items, _) = CameraScanner.find(applicationContext, allFolders = true, folders = CameraScanner.allowedFolders)
                if (items.isNotEmpty()) {
                    val constraints = CameraScanner.workConstraints(applicationContext)
                    val request = OneTimeWorkRequest.Builder(CameraSyncWorker::class.java)
                        .setInputData(Data.Builder().putBoolean("auto_new", true).build())
                        .addTag("phone-media-remote-scan")
                        .setBackoffCriteria(BackoffPolicy.LINEAR, 10, TimeUnit.SECONDS)
                        .setConstraints(constraints).build()
                    WorkManager.getInstance(applicationContext).enqueueUniqueWork(
                        "phone-media-auto-new", ExistingWorkPolicy.KEEP, request)
                }
            }
            return Result.success()
        }
        val id = work.getString("id")
        val action = work.getString("action")
        val input = Data.Builder().putString("remote_work_id", id).putString("remote_action", action)
        if (action == "preview_item" || action == "original_item") {
            if (action == "original_item") require(work.getString("volume") == "selection")
            input.putString("remote_asset_id", work.getString("asset_id"))
                .putString("remote_revision", work.getString("revision"))
                .putLong("remote_size", work.getLong("size"))
        } else if (action == "scan_all") {
            val values = work.getJSONArray("folders")
            require(values.length() in 1..CameraScanner.allowedFolders.size)
            val folders = (0 until values.length()).map { values.getString(it) }
            require(folders.toSet().size == folders.size && folders.all { it in CameraScanner.allowedFolders })
            input.putStringArray("remote_folders", folders.toTypedArray())
        }
        val constraints = CameraScanner.workConstraints(applicationContext)
        val request = OneTimeWorkRequest.Builder(CameraSyncWorker::class.java)
            .setInputData(input.build())
            .addTag("phone-media-remote-scan")
            .setBackoffCriteria(BackoffPolicy.LINEAR, 10, TimeUnit.SECONDS)
            .setConstraints(constraints).build()
        WorkManager.getInstance(applicationContext).enqueueUniqueWork(
            "phone-media-remote-$id", ExistingWorkPolicy.KEEP, request)
        Result.success()
    } catch (e: Exception) {
        applicationContext.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
            .putString("remote_poll_status", "Laptop check failed (${e.javaClass.simpleName}).").apply()
        Result.retry()
    } }
}
