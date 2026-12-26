package studio.phonemedia

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import androidx.work.WorkManager
import org.json.JSONObject
import java.io.File
import java.util.concurrent.CopyOnWriteArraySet

object SyncState {
    data class Snapshot(
        val running: Boolean = false,
        val checking: Boolean = false,
        val connected: Boolean = false,
        val activity: String = "Idle — ready",
        val lastError: String? = null,
        val lastContactMs: Long = 0L,
        val analysed: Int = 0,
        val indexed: Int = 0,
        val pending: Int = 0,
        val reviewState: String = "idle",
        val reviewMessage: String = "",
        val queuedWorkCount: Int = 0,
        val nextAction: String? = null,
        val catalogueAssets: Int = 0,
        val sentThisRun: Int = 0,
        val trashQueuedCount: Int = 0,
        val transport: String = "",
    )

    private val mainHandler = Handler(Looper.getMainLooper())
    private val listeners = CopyOnWriteArraySet<(Snapshot) -> Unit>()

    @Volatile
    var current: Snapshot = Snapshot()
        private set

    fun hydrate(context: Context) {
        if (current.lastContactMs > 0L || current.running) return
        val prefs = context.getSharedPreferences("phone_media", Context.MODE_PRIVATE)
        val raw = prefs.getString("last_status_json", null)
        val lastMs = prefs.getLong("last_contact_ms", 0L)
        val lastAct = prefs.getString("camera_sync_status", null) ?: "Idle — ready"
        val lastErr = prefs.getString("last_sync_error", null)
        var snap = current.copy(activity = lastAct, lastError = lastErr, lastContactMs = lastMs)
        if (raw != null) {
            try {
                snap = applyStatusJson(snap, JSONObject(raw), lastMs, connected = false)
            } catch (_: Exception) {
            }
        }
        current = snap
    }

    fun applyStatusJson(base: Snapshot, json: JSONObject, contactMs: Long, connected: Boolean = true): Snapshot {
        val review = json.optJSONObject("review")
        val work = json.optJSONObject("work")
        return base.copy(
            connected = connected,
            lastContactMs = contactMs,
            lastError = if (connected) null else base.lastError,
            analysed = review?.optInt("analysed", base.analysed) ?: base.analysed,
            indexed = review?.optInt("indexed", base.indexed) ?: base.indexed,
            pending = review?.optInt("pending", base.pending) ?: base.pending,
            reviewState = review?.optString("state", base.reviewState) ?: base.reviewState,
            reviewMessage = review?.optString("message", base.reviewMessage) ?: base.reviewMessage,
            queuedWorkCount = work?.optInt("pending_count", 0) ?: 0,
            nextAction = work?.optString("next_action")?.takeIf { it.isNotEmpty() && it != "null" },
            catalogueAssets = json.optInt("catalogue_assets", base.catalogueAssets),
            trashQueuedCount = json.optInt("trash_pending_count", base.trashQueuedCount),
            transport = json.optString("transport").takeIf { it.isNotEmpty() && it != "null" }?.let {
                when (it) {
                    "usb-adb" -> "USB ADB"
                    "tailscale" -> "Tailscale"
                    else -> "LAN"
                }
            } ?: PairedClient.lastTransport.ifEmpty { base.transport },
        )
    }

    fun saveStatusJson(context: Context, json: JSONObject) {
        val now = System.currentTimeMillis()
        context.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
            .putString("last_status_json", json.toString())
            .putLong("last_contact_ms", now)
            .apply()
        update { applyStatusJson(it, json, now, connected = true) }
    }

    fun update(context: Context? = null, transform: (Snapshot) -> Snapshot) {
        val next = transform(current)
        current = next
        if (context != null) {
            val edit = context.getSharedPreferences("phone_media", Context.MODE_PRIVATE).edit()
                .putString("camera_sync_status", next.activity)
            if (next.lastError != null) edit.putString("last_sync_error", next.lastError)
            else edit.remove("last_sync_error")
            edit.apply()
        }
        mainHandler.post {
            for (listener in listeners) {
                try {
                    listener(next)
                } catch (_: Exception) {
                }
            }
        }
    }

    fun subscribe(listener: (Snapshot) -> Unit) {
        listeners.add(listener)
        listener(current)
    }

    fun unsubscribe(listener: (Snapshot) -> Unit) {
        listeners.remove(listener)
    }
}

class LiveSyncService : Service() {
    companion object {
        const val ACTION_START = "studio.phonemedia.action.START_SYNC"
        const val ACTION_STOP = "studio.phonemedia.action.STOP_SYNC"
        private const val CHANNEL_ID = "phone_media_sync"
        private const val NOTIF_ID = 4201

        @Volatile
        private var stopRequested = false

        fun startSync(context: Context) {
            stopRequested = false
            val intent = Intent(context, LiveSyncService::class.java).setAction(ACTION_START)
            if (Build.VERSION.SDK_INT >= 26) {
                try {
                    context.startForegroundService(intent)
                } catch (_: Exception) {
                    context.startService(intent)
                }
            } else {
                context.startService(intent)
            }
        }

        fun stopSync(context: Context) {
            stopRequested = true
            WorkManager.getInstance(context).cancelAllWorkByTag("phone-media-remote-poll-now")
            WorkManager.getInstance(context).cancelAllWorkByTag("phone-media-remote-scan")
            SyncState.update(context) {
                it.copy(
                    running = false,
                    checking = false,
                    activity = "Stopped by you",
                    lastError = null,
                )
            }
            val intent = Intent(context, LiveSyncService::class.java).setAction(ACTION_STOP)
            try {
                context.startService(intent)
            } catch (_: Exception) {
            }
        }
    }

    @Volatile
    private var workerThread: Thread? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopRequested = true
                workerThread?.interrupt()
                stopForegroundCompat()
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_START -> {
                stopRequested = false
                if (workerThread?.isAlive == true) {
                    updateNotification("Already running — ${SyncState.current.activity}")
                    return START_NOT_STICKY
                }
                startForegroundCompat("Checking laptop…")
                val thread = Thread {
                    try {
                        runSyncLoop()
                    } finally {
                        workerThread = null
                        stopForegroundCompat()
                        stopSelf()
                    }
                }
                workerThread = thread
                thread.start()
                return START_NOT_STICKY
            }
            else -> {
                stopSelf()
                return START_NOT_STICKY
            }
        }
    }

    override fun onDestroy() {
        stopRequested = true
        workerThread?.interrupt()
        super.onDestroy()
    }

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            if (nm.getNotificationChannel(CHANNEL_ID) == null) {
                val ch = NotificationChannel(
                    CHANNEL_ID,
                    "Phone Media Sync",
                    NotificationManager.IMPORTANCE_LOW,
                ).apply {
                    description = "Shows live sync progress and a Stop button"
                    setShowBadge(false)
                }
                nm.createNotificationChannel(ch)
            }
        }
    }

    private fun buildNotification(text: String): Notification {
        ensureChannel()
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val piFlags = if (Build.VERSION.SDK_INT >= 23) PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        else PendingIntent.FLAG_UPDATE_CURRENT
        val openPi = PendingIntent.getActivity(this, 0, openIntent, piFlags)
        val stopIntent = Intent(this, LiveSyncService::class.java).setAction(ACTION_STOP)
        val stopPi = PendingIntent.getService(this, 1, stopIntent, piFlags)
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL_ID)
        else @Suppress("DEPRECATION") Notification.Builder(this)
        return builder
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setContentTitle("Phone Media Companion")
            .setContentText(text)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(openPi)
            .addAction(Notification.Action.Builder(null as android.graphics.drawable.Icon?, "Stop", stopPi).build())
            .build()
    }

    private fun startForegroundCompat(text: String) {
        try {
            val n = buildNotification(text)
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(NOTIF_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            } else {
                startForeground(NOTIF_ID, n)
            }
        } catch (_: Exception) {
            // Proceed even if notification/foreground start is restricted by OS policy.
        }
    }

    private fun updateNotification(text: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        try {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            nm.notify(NOTIF_ID, buildNotification(text))
        } catch (_: Exception) {
        }
    }

    private fun stopForegroundCompat() {
        try {
            if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_REMOVE)
            else @Suppress("DEPRECATION") stopForeground(true)
        } catch (_: Exception) {
        }
    }

    private fun runSyncLoop() {
        val ctx = applicationContext
        SyncState.update(ctx) {
            it.copy(running = true, checking = true, sentThisRun = 0, lastError = null, activity = "Checking laptop…")
        }
        updateNotification("Checking laptop…")

        if (try { PairingStore.load(ctx) == null } catch (_: Exception) { true }) {
            SyncState.update(ctx) {
                it.copy(running = false, checking = false, connected = false, activity = "Not paired with laptop yet", lastError = "Open Pairing & Setup to pair first.")
            }
            return
        }

        if (!CameraScanner.isNetworkAllowed(ctx) && !PairedClient.usbTunnelReachable(ctx)) {
            val msg = if (CameraScanner.allowMobileData(ctx)) "No internet or USB ADB connection"
            else "On mobile data (enable 'Allow mobile data' or plug in USB)"
            SyncState.update(ctx) {
                it.copy(running = false, checking = false, activity = msg, lastError = msg)
            }
            return
        }

        // 1. Live status check
        try {
            val statusJson = PairedClient.fetchStatus(ctx)
            SyncState.saveStatusJson(ctx, statusJson)
        } catch (e: Exception) {
            val reason = friendlyError(e)
            SyncState.update(ctx) {
                it.copy(running = false, checking = false, connected = false, activity = "Can't reach laptop", lastError = reason)
            }
            return
        }

        if (stopRequested) {
            finishStopped(ctx)
            return
        }

        SyncState.update(ctx) { it.copy(checking = false) }
        var totalSent = 0
        var handledAny = false

        // 2. Execute all queued requests from the laptop
        while (!stopRequested) {
            val work = try {
                PairedClient.pendingWork(ctx)
            } catch (e: Exception) {
                SyncState.update(ctx) {
                    it.copy(running = false, connected = false, activity = "Connection lost", lastError = friendlyError(e))
                }
                return
            }

            if (work == null) break
            handledAny = true
            val workId = work.getString("id")
            val action = work.getString("action")

            try {
                when (action) {
                    "original_item" -> {
                        if (checkSelfPermission(android.Manifest.permission.ACCESS_MEDIA_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                            SyncState.update(ctx) {
                                it.copy(running = false, activity = "Needs media-location permission", lastError = "Grant media access in Media permissions below.")
                            }
                            return
                        }
                        val assetId = work.getString("asset_id")
                        val revision = work.getString("revision")
                        val size = work.getLong("size")
                        val uri = CameraScanner.findRequestedPreview(ctx, assetId, revision, size)
                        if (uri == null) {
                            SyncState.update(ctx) { it.copy(running = false, activity = "Requested original unavailable", lastError = "File missing or modified on phone.") }
                            return
                        }
                        val label = "Sending 1 requested original…"
                        SyncState.update(ctx) { it.copy(activity = label) }
                        updateNotification(label)
                        PairedClient.sendRequestedOriginal(ctx, uri, revision, size, workId) { stopRequested }
                        totalSent += 1
                        SyncState.update(ctx) { it.copy(sentThisRun = totalSent, activity = "Original sent to laptop") }
                    }

                    "preview_item" -> {
                        val assetId = work.getString("asset_id")
                        val revision = work.getString("revision")
                        val size = work.getLong("size")
                        val uri = CameraScanner.findRequestedPreview(ctx, assetId, revision, size)
                        if (uri == null) {
                            SyncState.update(ctx) { it.copy(running = false, activity = "Requested preview unavailable", lastError = "File missing or modified on phone.") }
                            return
                        }
                        val label = "Sending 1 requested preview…"
                        SyncState.update(ctx) { it.copy(activity = label) }
                        updateNotification(label)
                        val temp = File.createTempFile("phone-preview-live-", ".zip", cacheDir)
                        try {
                            val writer = PreviewBundleWriter(ctx, CameraScanner.deviceId(ctx))
                            temp.outputStream().use { writer.createBundle(it, listOf(uri)) { stopRequested } }
                            if (stopRequested) { finishStopped(ctx); return }
                            PairedClient.send(ctx, temp, workId) { stopRequested }
                            PairedClient.completeScan(ctx, workId)
                            totalSent += 1
                            SyncState.update(ctx) { it.copy(sentThisRun = totalSent, activity = "Preview sent") }
                        } finally {
                            temp.delete()
                        }
                    }

                    "scan_camera", "scan_all" -> {
                        if (!CameraScanner.hasAccess(ctx)) {
                            SyncState.update(ctx) {
                                it.copy(running = false, activity = "Needs photo/video permission", lastError = "Open 'Media permissions' below and grant access.")
                            }
                            return
                        }
                        val allFolders = action == "scan_all"
                        val folders = if (allFolders) {
                            val arr = work.getJSONArray("folders")
                            (0 until arr.length()).map { arr.getString(it) }.toSet()
                        } else emptySet()

                        if (!allFolders) {
                            val label = "Checking Camera index…"
                            SyncState.update(ctx) { it.copy(activity = label) }
                            updateNotification(label)
                            val scope = CameraScanner.scope(ctx)
                            if (stopRequested) { finishStopped(ctx); return }
                            val refresh = PairedClient.reconcile(ctx, scope.ids.keys, scope.complete)
                            ScanIndex(ctx).use { index -> index.unmark(refresh.mapNotNull { scope.ids[it] }) }
                        }

                        var batchNum = 0
                        while (!stopRequested) {
                            if (cacheDir.usableSpace < 250_000_000L) {
                                SyncState.update(ctx) {
                                    it.copy(running = false, activity = "Low phone storage", lastError = "Free at least 250 MB for temporary previews.")
                                }
                                return
                            }
                            val (items, checkpoint) = CameraScanner.find(ctx, allFolders, folders)
                            if (items.isEmpty() || checkpoint == null) {
                                PairedClient.completeScan(ctx, workId)
                                break
                            }
                            batchNum += 1
                            val prepMsg = "Preparing batch $batchNum (${items.size} items)…"
                            SyncState.update(ctx) { it.copy(activity = prepMsg) }
                            updateNotification(prepMsg)
                            val temp = File.createTempFile("phone-preview-live-", ".zip", cacheDir)
                            try {
                                val writer = PreviewBundleWriter(ctx, CameraScanner.deviceId(ctx))
                                temp.outputStream().use {
                                    writer.createBundle(it, items, if (allFolders) folders else null, allowPartial = true) { stopRequested }
                                }
                                if (stopRequested) { finishStopped(ctx); return }
                                if (writer.sentCount > 0) {
                                    val sendMsg = "Sending batch $batchNum (${writer.sentCount} items, $totalSent sent)…"
                                    SyncState.update(ctx) { it.copy(activity = sendMsg) }
                                    updateNotification(sendMsg)
                                    PairedClient.send(ctx, temp, workId) { stopRequested }
                                    if (stopRequested) { finishStopped(ctx); return }
                                    totalSent += writer.sentCount
                                }
                                CameraScanner.commit(ctx, checkpoint)
                                val skipNote = if (writer.skippedCount > 0) " (${writer.skippedCount} unreadable skipped)" else ""
                                SyncState.update(ctx) {
                                    it.copy(sentThisRun = totalSent, activity = "Synced $totalSent preview(s)$skipNote… checking for more")
                                }
                                updateNotification("Synced $totalSent preview(s)$skipNote…")
                                // Refresh laptop status every batch so progress stays live
                                try {
                                    SyncState.saveStatusJson(ctx, PairedClient.fetchStatus(ctx))
                                } catch (_: Exception) {
                                }
                            } finally {
                                temp.delete()
                            }
                        }
                        if (stopRequested) { finishStopped(ctx); return }
                    }
                }
            } catch (e: Exception) {
                if (stopRequested || e is InterruptedException) {
                    finishStopped(ctx)
                    return
                }
                SyncState.update(ctx) {
                    it.copy(running = false, activity = "Sync interrupted", lastError = friendlyError(e))
                }
                return
            }
        }

        if (stopRequested) {
            finishStopped(ctx)
            return
        }

        // 3. Auto-detect & push any new unseen photos/videos when enabled
        if (!stopRequested && CameraScanner.autoSyncNew(ctx)) {
            if (!CameraScanner.hasAccess(ctx)) {
                SyncState.update(ctx) {
                    it.copy(
                        running = false,
                        checking = false,
                        activity = "Grant media access to auto-sync new photos & videos",
                        lastError = "Open 'Media access & permissions' below and allow access."
                    )
                }
                return
            }
            val label = "Scanning phone for new photos & videos…"
            SyncState.update(ctx) { it.copy(activity = label) }
            updateNotification(label)
            var totalSkipped = 0
            // Use filesDir/sync-tmp instead of cacheDir so Android/Samsung cannot evict temp ZIPs mid-sync.
            val tmpDir = File(filesDir, "sync-tmp").apply { mkdirs() }
            tmpDir.listFiles()?.forEach { it.delete() }
            while (!stopRequested) {
                if (tmpDir.usableSpace < 250_000_000L) {
                    SyncState.update(ctx) {
                        it.copy(running = false, activity = "Low phone storage", lastError = "Free at least 250 MB for temporary previews.")
                    }
                    return
                }
                val (items, checkpoint) = try {
                    CameraScanner.find(ctx, allFolders = true, folders = CameraScanner.allowedFolders)
                } catch (e: Exception) {
                    SyncState.update(ctx) {
                        it.copy(running = false, activity = "Could not scan gallery", lastError = friendlyError(e))
                    }
                    return
                }
                if (items.isEmpty() || checkpoint == null) break
                handledAny = true
                // Stream 1-by-1 so progress is instant, Stop keeps every sent item, and 1 bad file never blocks the rest.
                for (i in items.indices) {
                    if (stopRequested) { finishStopped(ctx); return }
                    val uri = items[i]
                    val stamp = checkpoint.stamps[i]
                    val prepMsg = "Syncing 1-by-1 (${totalSent} sent" + (if (totalSkipped > 0) ", $totalSkipped skipped" else "") + ")…"
                    SyncState.update(ctx) { it.copy(activity = prepMsg) }
                    if (totalSent % 5 == 0) updateNotification(prepMsg)
                    tmpDir.mkdirs()
                    val temp = File.createTempFile("phone-preview-1x1-", ".zip", tmpDir)
                    var wroteBundle = false
                    try {
                        val writer = PreviewBundleWriter(ctx, CameraScanner.deviceId(ctx))
                        temp.outputStream().use {
                            writer.createBundle(it, listOf(uri), CameraScanner.allowedFolders, allowPartial = true) { stopRequested }
                        }
                        if (stopRequested) { finishStopped(ctx); return }
                        if (writer.sentCount == 0 || !temp.isFile || temp.length() !in 1L..100_000_000L) {
                            totalSkipped += 1
                            try {
                                CameraScanner.commit(ctx, CameraScanner.Checkpoint(checkpoint.version, listOf(stamp)))
                            } catch (_: Exception) {
                            }
                            continue
                        }
                        wroteBundle = true
                        PairedClient.send(ctx, temp, workId = null) { stopRequested }
                        if (stopRequested) { finishStopped(ctx); return }
                        try {
                            CameraScanner.commit(ctx, CameraScanner.Checkpoint(checkpoint.version, listOf(stamp)))
                        } catch (_: Exception) {
                        }
                        totalSent += 1
                        val okMsg = "Sent $totalSent preview(s)" + (if (totalSkipped > 0) " ($totalSkipped skipped)" else "")
                        SyncState.update(ctx) { it.copy(sentThisRun = totalSent, activity = okMsg) }
                        if (totalSent % 5 == 0) {
                            updateNotification(okMsg)
                            try {
                                SyncState.saveStatusJson(ctx, PairedClient.fetchStatus(ctx))
                            } catch (_: Exception) {
                            }
                        }
                    } catch (e: Exception) {
                        if (stopRequested || e is InterruptedException) { finishStopped(ctx); return }
                        if (!wroteBundle || e is java.io.FileNotFoundException) {
                            // Local read or transient temp-file error — skip just this 1 file and keep going
                            totalSkipped += 1
                            try {
                                CameraScanner.commit(ctx, CameraScanner.Checkpoint(checkpoint.version, listOf(stamp)))
                            } catch (_: Exception) {
                            }
                            continue
                        }
                        if (e is IllegalArgumentException && e.message?.startsWith("Preview bundle size") == true) {
                            totalSkipped += 1
                            try {
                                CameraScanner.commit(ctx, CameraScanner.Checkpoint(checkpoint.version, listOf(stamp)))
                            } catch (_: Exception) {
                            }
                            continue
                        }
                        // Upload/network error — stop cleanly with exact reason saved
                        SyncState.update(ctx) {
                            it.copy(running = false, activity = "Auto-sync interrupted", lastError = friendlyError(e))
                        }
                        return
                    } finally {
                        temp.delete()
                    }
                }
            }
        }

        if (stopRequested) {
            finishStopped(ctx)
            return
        }

        // 4. Final status refresh
        try {
            SyncState.saveStatusJson(ctx, PairedClient.fetchStatus(ctx))
        } catch (_: Exception) {
        }

        val doneMsg = when {
            totalSent > 0 -> "Done — sent $totalSent new preview(s) to laptop"
            handledAny -> "All caught up — no new photos or videos"
            CameraScanner.autoSyncNew(ctx) -> "All caught up — no new photos or videos"
            else -> "Connected — no scan requested by laptop"
        }
        SyncState.update(ctx) {
            it.copy(running = false, checking = false, activity = doneMsg, lastError = null)
        }
    }

    private fun finishStopped(ctx: Context) {
        SyncState.update(ctx) {
            it.copy(running = false, checking = false, activity = "Stopped by you", lastError = null)
        }
    }

    private fun friendlyError(e: Exception): String {
        val name = e.javaClass.simpleName
        return when {
            name.contains("SocketTimeout") || name.contains("ConnectException") -> "Laptop unreachable. Check USB cable or Tailscale."
            name.contains("Certificate") || name.contains("SSL") -> "TLS certificate mismatch. Re-pair if the laptop key changed."
            name.contains("UnknownHost") -> "Invalid laptop address."
            else -> "${name}: ${e.message?.take(140) ?: "unknown"}"
        }
    }
}
