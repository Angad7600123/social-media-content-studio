package studio.phonemedia

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.os.Bundle
import android.os.Build
import android.content.pm.PackageManager
import android.provider.OpenableColumns
import android.provider.DocumentsContract
import android.provider.MediaStore
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.LinearLayout
import android.widget.EditText
import android.widget.TextView
import android.widget.ScrollView
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequest
import androidx.work.Data
import androidx.work.OneTimeWorkRequest
import androidx.work.ExistingWorkPolicy
import androidx.work.WorkManager
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.OutputStream
import java.io.InputStream
import java.net.URL
import java.net.InetAddress
import java.net.Inet4Address
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager
import java.util.UUID
import java.util.concurrent.TimeUnit
import java.security.MessageDigest
import java.time.Instant
import java.time.ZoneId
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class MainActivity : Activity() {
    private val selected = mutableListOf<Uri>()
    private val selectedRevisions = mutableMapOf<Uri, String>()
    private var pendingCheckpoint: CameraScanner.Checkpoint? = null
    private lateinit var status: TextView
    @Volatile private var hashingCancelled = false
    @Volatile private var hashingInProgress = false
    private val deviceId by lazy { CameraScanner.deviceId(this) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        actionBar?.hide()
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(36, 48, 36, 36)
            gravity = Gravity.CENTER_HORIZONTAL
        }
        status = TextView(this).apply {
            text = getSharedPreferences("phone_media", MODE_PRIVATE)
                .getString("camera_sync_status", null) ?: "Choose photos or videos to get started."
            textSize = 18f
        }
        panel.addView(status)
        val previousCount = getSharedPreferences("phone_media", MODE_PRIVATE).getInt("camera_pending_count", -1)
        if (previousCount >= 0) panel.addView(TextView(this).apply {
            text = "Last background check found up to $previousCount new Camera items. It did not send files."
        })
        if (!getSharedPreferences("phone_media", MODE_PRIVATE).getBoolean("camera_scope_complete", true)) {
            panel.addView(TextView(this).apply {
                text = "More than 20,000 Camera items are visible. The laptop could not fully reconcile removed or restricted items."
            })
        }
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
            text = "Find new Camera media"
            setOnClickListener {
                if (!CameraScanner.hasAccess(this@MainActivity)) {
                    AlertDialog.Builder(this@MainActivity)
                        .setMessage("Allow access to photos and videos so this app can find new Camera items. Android may offer full or selected-item access. The app scans only DCIM/Camera.")
                        .setPositiveButton("Choose access") { _, _ -> requestMediaAccess() }
                        .setNegativeButton("Cancel", null).show()
                    return@setOnClickListener
                }
                status.text = "Looking for Camera items…"
                Thread {
                    try {
                        val result = CameraScanner.find(this@MainActivity)
                        runOnUiThread {
                            selected.clear()
                            selected.addAll(result.first)
                            selectedRevisions.clear()
                            pendingCheckpoint = result.second
                            status.text = if (selected.isEmpty()) "No new permitted Camera items found."
                                else "${selected.size} Camera items found. Send previews to advance the scan."
                        }
                    } catch (e: Exception) {
                        runOnUiThread { status.text = "Camera scan could not complete. Check media access." }
                    }
                }.start()
            }
        })
        panel.addView(Button(this).apply {
            text = "Choose Camera access"
            setOnClickListener {
                AlertDialog.Builder(this@MainActivity)
                    .setMessage("Android will ask which photos and videos the app may access. Choose selected items to limit the Camera sync.")
                    .setPositiveButton("Choose access") { _, _ -> requestMediaAccess() }
                    .setNegativeButton("Cancel", null).show()
            }
        })
        panel.addView(Button(this).apply {
            text = "Enable background Camera count"
            setOnClickListener {
                if (!CameraScanner.hasAccess(this@MainActivity)) {
                    status.text = "First grant media access using Find new Camera media."
                    return@setOnClickListener
                }
                val constraints = Constraints.Builder().setRequiresCharging(true)
                    .setRequiredNetworkType(NetworkType.UNMETERED).build()
                val work = PeriodicWorkRequest.Builder(CameraCountWorker::class.java, 6, TimeUnit.HOURS)
                    .setConstraints(constraints).build()
                WorkManager.getInstance(this@MainActivity).enqueueUniquePeriodicWork(
                    "phone-media-camera-count", ExistingPeriodicWorkPolicy.UPDATE, work)
                status.text = "Background counting enabled while charging on unmetered Wi-Fi. Previews are not sent automatically."
            }
        })
        panel.addView(Button(this).apply {
            text = "Stop background Camera count"
            setOnClickListener {
                WorkManager.getInstance(this@MainActivity).cancelUniqueWork("phone-media-camera-count")
                status.text = "Background counting stopped."
            }
        })
        val address = EditText(this).apply { hint = "Laptop address, for example 192.168.1.2:8766" }
        val fingerprint = EditText(this).apply { hint = "Certificate SHA-256 from laptop" }
        val code = EditText(this).apply {
            hint = "One-time code from laptop"
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val link = intent?.data
        if (link?.scheme == "phonemedia" && link.host == "pair") {
            val hostValue = link.getQueryParameter("h") ?: ""
            val pinValue = try {
                android.util.Base64.decode(link.getQueryParameter("p") ?: "",
                    android.util.Base64.URL_SAFE or android.util.Base64.NO_WRAP or android.util.Base64.NO_PADDING)
                    .joinToString("") { "%02x".format(it.toInt() and 0xff) }
            } catch (e: Exception) { "" }
            val codeValue = link.getQueryParameter("c") ?: ""
            if (hostValue.length <= 64 && pinValue.matches(Regex("[a-f0-9]{64}")) &&
                codeValue.matches(Regex("[A-Za-z0-9_-]{32,128}"))) {
                address.setText(hostValue)
                fingerprint.setText(pinValue)
                code.setText(codeValue)
                status.text = "Connection details received. Choose the matching action below."
                val mediaValue = link.getQueryParameter("u") ?: ""
                if (mediaValue.matches(Regex("content://media/external_primary/(images|video)/media/[0-9]+"))) {
                    selected.clear()
                    selected.add(Uri.parse(mediaValue))
                    status.text = "One item selected for this transfer. Review before sending."
                }
            }
        }
        savedInstanceState?.getStringArrayList("selected_uris")?.let { values ->
            selected.clear()
            selected.addAll(values.map(Uri::parse))
            val revisions = savedInstanceState.getStringArrayList("selected_revisions")
            selectedRevisions.clear()
            selected.forEachIndexed { index, uri ->
                revisions?.getOrNull(index)?.takeIf { it.isNotEmpty() }?.let { selectedRevisions[uri] = it }
            }
            if (selected.isNotEmpty()) status.text = "${selected.size} item(s) selected. Send previews or save a bundle."
        }
        panel.addView(address)
        panel.addView(fingerprint)
        panel.addView(code)
        panel.addView(Button(this).apply {
            text = "Pair for automatic previews"
            setOnClickListener {
                val host = address.text.toString().trim().removePrefix("https://").trimEnd('/')
                val pin = fingerprint.text.toString().trim().lowercase()
                val token = code.text.toString().trim()
                if (!host.matches(Regex("[0-9.]+:[0-9]{1,5}")) ||
                    !pin.matches(Regex("[a-f0-9]{64}")) || token.length < 32) {
                    status.text = "Enter the paired receiver address, fingerprint and pairing code."
                    return@setOnClickListener
                }
                AlertDialog.Builder(this@MainActivity)
                    .setMessage("Pair with this laptop for future Camera preview transfers? Pairing alone does not start automatic transfers.")
                    .setPositiveButton("Pair") { _, _ ->
                        status.text = "Pairing…"
                        Thread {
                            try {
                                PairedClient.pair(this@MainActivity, host, pin, token)
                                runOnUiThread { code.setText(""); status.text = "Paired. Automatic preview sync remains off until enabled." }
                            } catch (e: Exception) {
                                runOnUiThread { status.text = "Pairing failed (${e.javaClass.simpleName}): ${e.message?.take(160) ?: "No detail"}" }
                            }
                        }.start()
                    }.setNegativeButton("Cancel", null).show()
            }
        })
        panel.addView(Button(this).apply {
            text = "Enable automatic Camera previews"
            setOnClickListener {
                if (!CameraScanner.hasAccess(this@MainActivity)) {
                    status.text = "First grant media access using Find new Camera media."
                    return@setOnClickListener
                }
                val paired = try { PairingStore.load(this@MainActivity) != null } catch (e: Exception) { false }
                if (!paired) { status.text = "Pair with the laptop first."; return@setOnClickListener }
                AlertDialog.Builder(this@MainActivity)
                    .setMessage("Automatically send Camera previews and metadata to the paired laptop while charging on unmetered Wi-Fi? Originals remain on the phone.")
                    .setPositiveButton("Enable") { _, _ ->
                        val constraints = Constraints.Builder().setRequiresCharging(true)
                            .setRequiredNetworkType(NetworkType.UNMETERED).build()
                        val work = PeriodicWorkRequest.Builder(CameraSyncWorker::class.java, 6, TimeUnit.HOURS)
                            .setConstraints(constraints).build()
                        WorkManager.getInstance(this@MainActivity).cancelUniqueWork("phone-media-camera-count")
                        WorkManager.getInstance(this@MainActivity).enqueueUniquePeriodicWork(
                            "phone-media-camera-sync", ExistingPeriodicWorkPolicy.UPDATE, work)
                        status.text = "Automatic Camera previews enabled. Timing depends on Android."
                    }.setNegativeButton("Cancel", null).show()
            }
        })
        panel.addView(Button(this).apply {
            text = "Sync selected item in background"
            setOnClickListener {
                if (selected.size != 1) { status.text = "Choose exactly one item for selected background sync."; return@setOnClickListener }
                val uri = selected.single()
                if (try { PairingStore.load(this@MainActivity) == null } catch (_: Exception) { true }) {
                    status.text = "Pair with the laptop first."; return@setOnClickListener
                }
                AlertDialog.Builder(this@MainActivity)
                    .setMessage("Sync previews of this one selected item to the paired laptop while charging on unmetered Wi-Fi? Its original stays on the phone.")
                    .setPositiveButton("Enable") { _, _ ->
                        try {
                            pauseSelectedSync()
                            val mediaPath = uri.toString()
                            val fullMediaRead = if (Build.VERSION.SDK_INT >= 33) {
                                (mediaPath.matches(Regex("content://media/external_primary/video/media/[0-9]+")) &&
                                    checkSelfPermission("android.permission.READ_MEDIA_VIDEO") == PackageManager.PERMISSION_GRANTED) ||
                                (mediaPath.matches(Regex("content://media/external_primary/images/media/[0-9]+")) &&
                                    checkSelfPermission("android.permission.READ_MEDIA_IMAGES") == PackageManager.PERMISSION_GRANTED)
                            } else uri.authority == MediaStore.AUTHORITY &&
                                checkSelfPermission(android.Manifest.permission.READ_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED
                            val alreadyGranted = fullMediaRead || contentResolver.persistedUriPermissions.any { it.uri == uri && it.isReadPermission }
                            if (!fullMediaRead) contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                            check(getSharedPreferences("phone_media", MODE_PRIVATE).edit()
                                .putString("selected_sync_uri", uri.toString())
                                .putBoolean("selected_sync_owns_grant", !alreadyGranted).remove("selected_sync_key").commit())
                            val constraints = Constraints.Builder().setRequiresCharging(true)
                                .setRequiredNetworkType(NetworkType.UNMETERED).build()
                            val work = PeriodicWorkRequest.Builder(CameraSyncWorker::class.java, 6, TimeUnit.HOURS)
                                .setInputData(Data.Builder().putString("selected_uri", uri.toString()).build())
                                .setConstraints(constraints).build()
                            WorkManager.getInstance(this@MainActivity).enqueueUniquePeriodicWork(
                                "phone-media-selected-sync", ExistingPeriodicWorkPolicy.UPDATE, work)
                            status.text = "Selected-item background previews enabled. Timing depends on Android."
                        } catch (_: Exception) {
                            pauseSelectedSync()
                            status.text = "Could not enable ongoing access to this selection. Choose it again."
                        }
                    }.setNegativeButton("Cancel", null).show()
            }
        })
        panel.addView(Button(this).apply {
            text = "Enable laptop scan requests"
            setOnClickListener {
                if (try { PairingStore.load(this@MainActivity) == null } catch (_: Exception) { true }) {
                    status.text = "Pair with the laptop first."; return@setOnClickListener
                }
                AlertDialog.Builder(this@MainActivity)
                    .setMessage("Allow this phone to check the paired laptop for Camera preview scan requests while charging on unmetered Wi-Fi? Originals remain on the phone.")
                    .setPositiveButton("Enable") { _, _ ->
                        val constraints = Constraints.Builder().setRequiresCharging(true)
                            .setRequiredNetworkType(NetworkType.UNMETERED).build()
                        val work = PeriodicWorkRequest.Builder(RemotePollWorker::class.java, 15, TimeUnit.MINUTES)
                            .setConstraints(constraints).build()
                        WorkManager.getInstance(this@MainActivity).enqueueUniquePeriodicWork(
                            "phone-media-remote-poll", ExistingPeriodicWorkPolicy.UPDATE, work)
                        status.text = "Laptop scan requests enabled. Android controls the check timing."
                    }.setNegativeButton("Cancel", null).show()
            }
        })
        panel.addView(Button(this).apply {
            text = "Check laptop requests now"
            setOnClickListener {
                if (try { PairingStore.load(this@MainActivity) == null } catch (_: Exception) { true }) {
                    status.text = "Pair with the laptop first."; return@setOnClickListener
                }
                val constraints = Constraints.Builder().setRequiresCharging(true)
                    .setRequiredNetworkType(NetworkType.UNMETERED).build()
                val work = OneTimeWorkRequest.Builder(RemotePollWorker::class.java)
                    .addTag("phone-media-remote-poll-now").setConstraints(constraints).build()
                WorkManager.getInstance(this@MainActivity).enqueueUniqueWork(
                    "phone-media-remote-poll-now", ExistingWorkPolicy.KEEP, work)
                status.text = "Laptop check scheduled. It runs while charging on unmetered Wi-Fi."
            }
        })
        panel.addView(Button(this).apply {
            text = "Pause automatic previews"
            setOnClickListener {
                WorkManager.getInstance(this@MainActivity).cancelUniqueWork("phone-media-camera-sync")
                WorkManager.getInstance(this@MainActivity).cancelUniqueWork("phone-media-remote-poll")
                WorkManager.getInstance(this@MainActivity).cancelAllWorkByTag("phone-media-remote-poll-now")
                WorkManager.getInstance(this@MainActivity).cancelAllWorkByTag("phone-media-remote-scan")
                pauseSelectedSync()
                getSharedPreferences("phone_media", MODE_PRIVATE).edit()
                    .putString("camera_sync_status", "Automatic previews are paused.").apply()
                status.text = "Automatic Camera previews paused. The laptop remains paired."
            }
        })
        panel.addView(Button(this).apply {
            text = "Stop automatic previews and unpair"
            setOnClickListener {
                WorkManager.getInstance(this@MainActivity).cancelUniqueWork("phone-media-camera-sync")
                WorkManager.getInstance(this@MainActivity).cancelUniqueWork("phone-media-remote-poll")
                WorkManager.getInstance(this@MainActivity).cancelAllWorkByTag("phone-media-remote-poll-now")
                WorkManager.getInstance(this@MainActivity).cancelAllWorkByTag("phone-media-remote-scan")
                pauseSelectedSync()
                status.text = "Removing pairing…"
                Thread {
                    val remote = try { PairedClient.unpair(this@MainActivity) } catch (e: Exception) {
                        try { PairingStore.clear(this@MainActivity) } catch (_: Exception) {}
                        false
                    }
                    runOnUiThread {
                        status.text = if (remote) "Automatic previews stopped and pairing removed."
                        else "Pairing removed on the phone. Revoke it on the laptop if it was offline."
                    }
                }.start()
            }
        })
        panel.addView(Button(this).apply {
            text = "Compare selected files by hash"
            setOnClickListener {
                if (hashingInProgress) { status.text = "A hash comparison is already running."; return@setOnClickListener }
                if (selected.isEmpty() || selected.size > 50) {
                    status.text = "Choose between one and 50 items already in the laptop catalogue."
                    return@setOnClickListener
                }
                if (checkSelfPermission(android.Manifest.permission.ACCESS_MEDIA_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                    AlertDialog.Builder(this@MainActivity)
                        .setMessage("Android needs media access and permission to read original metadata. You can choose selected photos or videos. The app sends hashes, not originals.")
                        .setPositiveButton("Request permission") { _, _ ->
                            requestOriginalAccess()
                        }.setNegativeButton("Cancel", null).show()
                    return@setOnClickListener
                }
                val inputs = selected.toList()
                AlertDialog.Builder(this@MainActivity)
                    .setMessage("Read each selected file completely to compare hashes? This can take time and battery. No originals will be sent.")
                    .setPositiveButton("Compare") { _, _ ->
                        hashingCancelled = false
                        hashingInProgress = true
                        status.text = "Comparing selected files…"
                        Thread {
                            try {
                                val records = JSONArray()
                                inputs.forEach { uri ->
                                    if (hashingCancelled) error("Stopped")
                                    val revision = MediaIdentity.revision(this@MainActivity, uri)
                                        ?: error("File revision unavailable")
                                    val media = MediaIdentity.mediaUri(this@MainActivity, uri)
                                        ?: error("Original media unavailable")
                                    val original = MediaStore.setRequireOriginal(media)
                                    val digest = MessageDigest.getInstance("SHA-256")
                                    openOriginalStream(original)?.use { input ->
                                        val buffer = ByteArray(1024 * 1024)
                                        while (true) {
                                            if (hashingCancelled) error("Stopped")
                                            val count = input.read(buffer)
                                            if (count < 0) break
                                            digest.update(buffer, 0, count)
                                        }
                                    } ?: error("Cannot open original")
                                    check(MediaIdentity.revision(this@MainActivity, uri) == revision)
                                    records.put(JSONObject().put("id", MediaIdentity.assetId(this@MainActivity, uri))
                                        .put("revision", revision)
                                        .put("sha256", digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }))
                                }
                                if (hashingCancelled) error("Stopped")
                                PairedClient.sendHashes(this@MainActivity, records)
                                runOnUiThread { status.text = "Hashes recorded on the laptop. Review matches there." }
                            } catch (e: Exception) {
                                runOnUiThread { status.text = "Hash comparison stopped or failed. Ensure these items were indexed and unchanged." }
                            } finally { hashingInProgress = false }
                        }.start()
                    }.setNegativeButton("Cancel", null).show()
            }
        })
        panel.addView(Button(this).apply {
            text = "Stop hash comparison"
            setOnClickListener { hashingCancelled = true; status.text = "Stopping hash comparison…" }
        })
        panel.addView(Button(this).apply {
            text = "Send selected previews to laptop"
            setOnClickListener {
                if (selected.isEmpty()) { status.text = "Choose media first."; return@setOnClickListener }
                val host = address.text.toString().trim().removePrefix("https://").trimEnd('/')
                val pin = fingerprint.text.toString().trim().lowercase()
                val token = code.text.toString().trim()
                if (!host.matches(Regex("[0-9.]+:[0-9]{1,5}")) ||
                    !pin.matches(Regex("[a-f0-9]{64}")) || token.length < 32) {
                    status.text = "Enter the address, fingerprint and one-time code from the laptop."
                    return@setOnClickListener
                }
                val inputs = selected.toList()
                val checkpoint = pendingCheckpoint
                if (inputs.size > 50 || cacheDir.usableSpace < 250_000_000L) {
                    status.text = "Choose up to 50 items and ensure at least 250 MB is free."
                    return@setOnClickListener
                }
                status.text = "Preparing selected previews…"
                Thread {
                    val tmp = java.io.File.createTempFile("phone-previews-", ".zip", cacheDir)
                    try {
                        tmp.outputStream().use { createBundle(it, inputs) }
                        sendBundle(host, pin, token, tmp)
                        val advanced = if (checkpoint == null) true else try {
                            CameraScanner.commit(this@MainActivity, checkpoint)
                            true
                        } catch (e: Exception) { false }
                        runOnUiThread {
                            if (checkpoint != null && advanced) {
                                if (pendingCheckpoint == checkpoint) pendingCheckpoint = null
                            }
                            code.setText("")
                            status.text = if (advanced) "Selected previews sent to the laptop. Originals remain on the phone."
                                else "Previews sent. The Camera index changed and will be checked again."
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
                val revision = selectedRevisions[uri] ?: MediaIdentity.revision(this@MainActivity, uri)
                if (revision == null) {
                    status.text = "This provider cannot supply a verifiable revision for the selected file."
                    return@setOnClickListener
                }
                val host = address.text.toString().trim().removePrefix("https://").trimEnd('/')
                val pin = fingerprint.text.toString().trim().lowercase()
                val token = code.text.toString().trim()
                if (!host.matches(Regex("[0-9.]+:[0-9]{1,5}")) ||
                    !pin.matches(Regex("[a-f0-9]{64}")) || token.length < 32) {
                    status.text = "Enter the new original-transfer session details."
                    return@setOnClickListener
                }
                if (checkSelfPermission(android.Manifest.permission.ACCESS_MEDIA_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                    AlertDialog.Builder(this@MainActivity)
                        .setMessage("Android needs media access and permission to read original metadata. Choose selected photos or videos to limit access. The selected original may include location metadata.")
                        .setPositiveButton("Request permission") { _, _ ->
                            requestOriginalAccess()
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
                            } catch (e: OriginalTransferException) {
                                runOnUiThread {
                                    status.text = if (e.failureType == "SecurityException")
                                        "Android denied access during ${e.stage}. Check photo and video access, then select the item again."
                                    else "Original transfer failed during ${e.stage} (${e.failureType}). Check access and try again."
                                }
                            } catch (e: Exception) {
                                runOnUiThread { status.text = "Original transfer failed (${e.javaClass.simpleName}). Check access and try again." }
                            }
                        }.start()
                    }.setNegativeButton("Cancel", null).show()
            }
        })
        showOrganizedLayout(panel, address, fingerprint, code, link != null)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        if (pendingCheckpoint == null) {
            outState.putStringArrayList("selected_uris", ArrayList(selected.map { it.toString() }))
            outState.putStringArrayList("selected_revisions", ArrayList(selected.map { selectedRevisions[it] ?: "" }))
        }
        super.onSaveInstanceState(outState)
    }

    private fun showOrganizedLayout(old: LinearLayout, address: EditText, fingerprint: EditText,
                                    code: EditText, connectionOpen: Boolean) {
        val dp: (Int) -> Int = { (it * resources.displayMetrics.density + 0.5f).toInt() }
        val ink = Color.rgb(28, 37, 52)
        val muted = Color.rgb(91, 104, 122)
        val accent = Color.rgb(48, 82, 163)
        fun shape(color: Int, radius: Int = 14): GradientDrawable = GradientDrawable().apply {
            setColor(color); cornerRadius = dp(radius).toFloat()
        }
        val children = (0 until old.childCount).map { old.getChildAt(it) }
        val buttons = children.filterIsInstance<Button>().associateBy { it.text.toString() }
        old.removeAllViews()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.rgb(245, 247, 251))
            setOnApplyWindowInsetsListener { view, insets ->
                val bars = if (Build.VERSION.SDK_INT >= 30) insets.getInsets(WindowInsets.Type.systemBars()) else null
                @Suppress("DEPRECATION")
                view.setPadding(0, bars?.top ?: insets.systemWindowInsetTop, 0, bars?.bottom ?: insets.systemWindowInsetBottom)
                insets
            }
        }
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(16), dp(20), dp(14))
            setBackgroundColor(Color.WHITE)
        }
        header.addView(TextView(this).apply {
            text = "Phone Media"; textSize = 23f; setTextColor(ink); setTypeface(null, Typeface.BOLD)
        })
        status.apply {
            textSize = 14f; setTextColor(muted); setPadding(0, dp(5), 0, 0)
            setLineSpacing(dp(2).toFloat(), 1f)
        }
        header.addView(status)
        root.addView(header)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(14), dp(16), dp(24))
        }
        fun label(text: String, detail: String) {
            content.addView(TextView(this).apply {
                this.text = text; textSize = 18f; setTextColor(ink); setTypeface(null, Typeface.BOLD)
                setPadding(dp(4), dp(6), dp(4), dp(2))
            })
            content.addView(TextView(this).apply {
                this.text = detail; textSize = 13f; setTextColor(muted)
                setPadding(dp(4), 0, dp(4), dp(12))
            })
        }
        fun action(container: LinearLayout, name: String, primary: Boolean = false) {
            val button = buttons[name] ?: error("Missing action: $name")
            button.apply {
                isAllCaps = false; textSize = 15f; minHeight = dp(48)
                setTextColor(if (primary) Color.WHITE else ink)
                background = shape(if (primary) accent else Color.WHITE)
                setPadding(dp(14), dp(9), dp(14), dp(9))
            }
            container.addView(button, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })
        }
        fun section(title: String, detail: String, open: Boolean = false, fill: (LinearLayout) -> Unit) {
            val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; visibility = if (open) View.VISIBLE else View.GONE }
            val toggle = Button(this).apply {
                isAllCaps = false; textSize = 15f; setTextColor(ink); gravity = Gravity.CENTER_VERTICAL or Gravity.START
                background = shape(Color.WHITE); minHeight = dp(56); setPadding(dp(14), dp(8), dp(14), dp(8))
                text = (if (open) "−  " else "+  ") + title
                contentDescription = "$title. $detail"
                setOnClickListener {
                    val expand = body.visibility != View.VISIBLE
                    body.visibility = if (expand) View.VISIBLE else View.GONE
                    text = (if (expand) "−  " else "+  ") + title
                }
            }
            content.addView(toggle, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })
            body.addView(TextView(this).apply {
                text = detail; textSize = 13f; setTextColor(muted); setPadding(dp(4), 0, dp(4), dp(8))
            })
            fill(body)
            content.addView(body)
        }
        label("Selected media", "Choose what to share. Originals remain on your phone unless you explicitly send one.")
        action(content, "Choose photos and videos", true)
        action(content, "Send selected previews to laptop")
        action(content, "Save preview bundle")
        section("Connection setup", "Pair with your laptop or enter details for a one-time transfer.", connectionOpen) { body ->
            for (field in listOf(address, fingerprint, code)) {
                field.apply { textSize = 14f; setSingleLine(true); setTextColor(ink); setHintTextColor(muted) }
                body.addView(field, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(6) })
            }
            action(body, "Pair for automatic previews")
        }
        section("Camera and automatic sync", "Camera access and background sync are optional.") { body ->
            children.filterIsInstance<TextView>().filter { it !is Button && it !is EditText && it !== status }.forEach {
                it.setTextColor(muted); it.textSize = 13f; body.addView(it)
            }
            action(body, "Find new Camera media")
            action(body, "Choose Camera access")
            action(body, "Enable automatic Camera previews")
            action(body, "Enable laptop scan requests")
            action(body, "Check laptop requests now")
            action(body, "Sync selected item in background")
            action(body, "Pause automatic previews")
            action(body, "Stop automatic previews and unpair")
            action(body, "Enable background Camera count")
            action(body, "Stop background Camera count")
        }
        section("More file tools", "These actions require your selection and separate confirmation.") { body ->
            action(body, "Send one selected original")
            action(body, "Compare selected files by hash")
            action(body, "Stop hash comparison")
        }
        root.addView(ScrollView(this).apply {
            isFillViewport = true; isVerticalScrollBarEnabled = true; addView(content)
        }, LinearLayout.LayoutParams(-1, 0, 1f))
        window.statusBarColor = Color.WHITE
        window.navigationBarColor = Color.rgb(245, 247, 251)
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        setContentView(root)
        root.requestApplyInsets()
    }

    @Deprecated("Legacy picker works across supported Android versions")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (resultCode != RESULT_OK || data == null) return
        if (requestCode == 1) {
            selected.clear()
            selectedRevisions.clear()
            pendingCheckpoint = null
            data.clipData?.let { clips -> for (i in 0 until clips.itemCount) selected.add(clips.getItemAt(i).uri) }
            if (selected.isEmpty()) data.data?.let { selected.add(it) }
            status.text = "${selected.size} item(s) selected. Send previews or save a bundle."
        } else if (requestCode == 2) {
            val destination = data.data ?: return
            val inputs = selected.toList()
            if (inputs.size > 50) {
                status.text = "Choose up to 50 items per bundle."
                return
            }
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

    private fun requestMediaAccess() {
        val permissions = if (Build.VERSION.SDK_INT >= 34) arrayOf(
            "android.permission.READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_VIDEO",
            "android.permission.READ_MEDIA_VISUAL_USER_SELECTED")
        else if (Build.VERSION.SDK_INT >= 33) arrayOf(
            "android.permission.READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_VIDEO")
        else arrayOf(android.Manifest.permission.READ_EXTERNAL_STORAGE)
        requestPermissions(permissions, 3)
    }

    private fun requestOriginalAccess() {
        val types = selected.mapNotNull { contentResolver.getType(it) }
        val photos = types.isEmpty() || types.any { it.startsWith("image/") }
        val videos = types.isEmpty() || types.any { it.startsWith("video/") }
        val permissions = mutableListOf(android.Manifest.permission.ACCESS_MEDIA_LOCATION)
        if (Build.VERSION.SDK_INT >= 33) {
            if (photos) permissions.add("android.permission.READ_MEDIA_IMAGES")
            if (videos) permissions.add("android.permission.READ_MEDIA_VIDEO")
            if (Build.VERSION.SDK_INT >= 34) permissions.add("android.permission.READ_MEDIA_VISUAL_USER_SELECTED")
        } else {
            permissions.add(android.Manifest.permission.READ_EXTERNAL_STORAGE)
        }
        requestPermissions(permissions.toTypedArray(), 4)
    }

    private fun pauseSelectedSync() {
        WorkManager.getInstance(this).cancelUniqueWork("phone-media-selected-sync")
        val prefs = getSharedPreferences("phone_media", MODE_PRIVATE)
        val previous = prefs.getString("selected_sync_uri", null)
        if (previous != null && prefs.getBoolean("selected_sync_owns_grant", false)) {
            try { contentResolver.releasePersistableUriPermission(Uri.parse(previous), Intent.FLAG_GRANT_READ_URI_PERMISSION) }
            catch (_: SecurityException) { }
        }
        prefs.edit().remove("selected_sync_uri").remove("selected_sync_owns_grant").remove("selected_sync_key").apply()
    }

    private fun openPinned(host: String, pin: String, path: String): HttpsURLConnection =
        PinnedConnection.openPinned(host, pin, path)

    private fun openOriginalStream(original: Uri): InputStream? {
        if (Build.VERSION.SDK_INT < 31) return contentResolver.openInputStream(original)
        val options = Bundle().apply { putBoolean(MediaStore.EXTRA_ACCEPT_ORIGINAL_MEDIA_FORMAT, true) }
        val mime = contentResolver.getType(original) ?: "application/octet-stream"
        return contentResolver.openTypedAssetFileDescriptor(original, mime, options)?.createInputStream()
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

    private class OriginalTransferException(val stage: String, val failureType: String, cause: Exception) : Exception(cause)

    private fun sendOriginal(host: String, pin: String, token: String, selectedUri: Uri, revision: String) {
        var stage = "identity verification"
        try {
        require(MediaIdentity.revision(this, selectedUri) == revision)
        val mediaUri = MediaIdentity.mediaUri(this, selectedUri) ?: error("Original media unavailable")
        val original = MediaStore.setRequireOriginal(mediaUri)
        val digest = MessageDigest.getInstance("SHA-256")
        var length = 0L
        stage = "opening the original format"
        openOriginalStream(original)?.use { input ->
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
        stage = "revision verification"
        require(MediaIdentity.revision(this, selectedUri) == revision)
        val checksum = digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
        val identity = MediaIdentity.assetId(this, selectedUri)
        stage = "secure connection"
        val connection = openPinned(host, pin, "/original")
        try {
            connection.setFixedLengthStreamingMode(length)
            connection.setRequestProperty("X-Phone-Code", token)
            connection.setRequestProperty("X-Device", deviceId)
            connection.setRequestProperty("X-Volume", "selection")
            connection.setRequestProperty("X-Media-Id", identity)
            connection.setRequestProperty("X-Revision", revision)
            connection.setRequestProperty("X-Original-SHA256", checksum)
            stage = "sending original bytes"
            connection.outputStream.use { output ->
                openOriginalStream(original)?.use { input -> input.copyTo(output) }
                    ?: error("Cannot reopen original")
            }
            stage = "receiver confirmation"
            if (connection.responseCode != 200) error("Original transfer rejected")
            connection.inputStream.close()
        } finally { connection.disconnect() }
        } catch (e: Exception) { throw OriginalTransferException(stage, e.javaClass.simpleName, e) }
    }

    private fun createBundle(output: OutputStream, inputs: List<Uri>) {
        val writer = PreviewBundleWriter(this, deviceId)
        writer.createBundle(output, inputs)
        selectedRevisions.putAll(writer.selectedRevisions)
    }
}
