package studio.phonemedia

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequest
import androidx.work.WorkManager
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.util.concurrent.TimeUnit
import javax.net.ssl.HttpsURLConnection

class MainActivity : Activity() {
    private val selected = mutableListOf<Uri>()
    private val selectedRevisions = mutableMapOf<Uri, String>()
    private var pendingCheckpoint: CameraScanner.Checkpoint? = null
    @Volatile private var hashingCancelled = false
    @Volatile private var hashingInProgress = false
    private val deviceId by lazy { CameraScanner.deviceId(this) }

    private val uiHandler = Handler(Looper.getMainLooper())
    private var pollActive = false
    @Volatile private var refreshInFlight = false
    private var askedNotifPermission = false

    // Live UI views
    private lateinit var connPill: TextView
    private lateinit var pairText: TextView
    private lateinit var networkText: TextView
    private lateinit var lastContactText: TextView
    private lateinit var aiProgressText: TextView
    private lateinit var aiProgressBar: ProgressBar
    private lateinit var aiStateText: TextView
    private lateinit var queuedText: TextView
    private lateinit var activityText: TextView
    private lateinit var errorText: TextView
    private lateinit var startBtn: Button
    private lateinit var stopBtn: Button
    private lateinit var accessBadge: TextView
    private lateinit var manualStatus: TextView
    private lateinit var autoPollSwitch: Switch
    private lateinit var mobileDataSwitch: Switch
    private lateinit var trashCard: LinearLayout
    private lateinit var trashTitleText: TextView
    private lateinit var trashBtn: Button
    private val REQ_TRASH = 42
    private var pendingTrashMatched: List<Pair<String, String>> = emptyList()
    private var pendingTrashMissing: List<Pair<String, String>> = emptyList()

    private val syncListener: (SyncState.Snapshot) -> Unit = { snap ->
        renderSnapshot(snap)
    }

    private val periodicStatusRefresh = object : Runnable {
        override fun run() {
            if (!pollActive) return
            refreshStatusAsync()
            uiHandler.postDelayed(this, 5000L)
        }
    }

    // Colors
    private val ink = Color.rgb(20, 29, 44)
    private val muted = Color.rgb(92, 106, 125)
    private val bg = Color.rgb(242, 245, 250)
    private val cardBg = Color.WHITE
    private val border = Color.rgb(220, 226, 236)
    private val accent = Color.rgb(37, 99, 235)
    private val dangerBg = Color.rgb(254, 226, 226)
    private val dangerText = Color.rgb(185, 28, 28)
    private val okBg = Color.rgb(220, 252, 231)
    private val okText = Color.rgb(21, 128, 61)
    private val warnBg = Color.rgb(254, 243, 199)
    private val warnText = Color.rgb(161, 98, 7)
    private val offBg = Color.rgb(229, 231, 235)
    private val offText = Color.rgb(75, 85, 99)

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density + 0.5f).toInt()

    private fun roundRect(fill: Int, radiusDp: Int = 14, strokeColor: Int = Color.TRANSPARENT, strokeDp: Int = 0): GradientDrawable =
        GradientDrawable().apply {
            setColor(fill)
            cornerRadius = dp(radiusDp).toFloat()
            if (strokeDp > 0) setStroke(dp(strokeDp), strokeColor)
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        actionBar?.hide()
        SyncState.hydrate(this)

        val address = EditText(this).apply { hint = "Laptop Tailscale IP:port (e.g. 100.94.134.46:8768)" }
        val fingerprint = EditText(this).apply { hint = "Certificate SHA-256 from laptop" }
        val code = EditText(this).apply {
            hint = "One-time pairing code"
            inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        val link = intent?.data
        var pairingOpen = false
        if (link?.scheme == "phonemedia" && link.host == "pair") {
            val hostValue = link.getQueryParameter("h") ?: ""
            val pinValue = try {
                android.util.Base64.decode(
                    link.getQueryParameter("p") ?: "",
                    android.util.Base64.URL_SAFE or android.util.Base64.NO_WRAP or android.util.Base64.NO_PADDING
                ).joinToString("") { "%02x".format(it.toInt() and 0xff) }
            } catch (_: Exception) { "" }
            val codeValue = link.getQueryParameter("c") ?: ""
            if (hostValue.length <= 64 && pinValue.matches(Regex("[a-f0-9]{64}")) &&
                codeValue.matches(Regex("[A-Za-z0-9_-]{32,128}"))
            ) {
                address.setText(hostValue)
                fingerprint.setText(pinValue)
                code.setText(codeValue)
                pairingOpen = true
                val mediaValue = link.getQueryParameter("u") ?: ""
                if (mediaValue.matches(Regex("content://media/external_primary/(images|video)/media/[0-9]+"))) {
                    selected.clear()
                    selected.add(Uri.parse(mediaValue))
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
        }

        buildUi(address, fingerprint, code, pairingOpen)
        SyncState.subscribe(syncListener)
    }

    override fun onResume() {
        super.onResume()
        updatePermissionUi()
        pollActive = true
        uiHandler.removeCallbacks(periodicStatusRefresh)
        uiHandler.post(periodicStatusRefresh)
    }

    override fun onPause() {
        pollActive = false
        uiHandler.removeCallbacks(periodicStatusRefresh)
        super.onPause()
    }

    override fun onDestroy() {
        SyncState.unsubscribe(syncListener)
        super.onDestroy()
    }

    override fun onNewIntent(intent: Intent?) {
        super.onNewIntent(intent)
        setIntent(intent)
        refreshStatusAsync()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        if (pendingCheckpoint == null) {
            outState.putStringArrayList("selected_uris", ArrayList(selected.map { it.toString() }))
            outState.putStringArrayList("selected_revisions", ArrayList(selected.map { selectedRevisions[it] ?: "" }))
        }
        super.onSaveInstanceState(outState)
    }

    private fun buildUi(address: EditText, fingerprint: EditText, code: EditText, pairingOpen: Boolean) {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(bg)
            setOnApplyWindowInsetsListener { view, insets ->
                val bars = if (Build.VERSION.SDK_INT >= 30) insets.getInsets(WindowInsets.Type.systemBars()) else null
                @Suppress("DEPRECATION")
                view.setPadding(0, bars?.top ?: insets.systemWindowInsetTop, 0, bars?.bottom ?: insets.systemWindowInsetBottom)
                insets
            }
        }

        // Top Bar
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(20), dp(14), dp(20), dp(14))
            setBackgroundColor(Color.WHITE)
        }
        header.addView(TextView(this).apply {
            text = "Phone Media"
            textSize = 21f
            setTextColor(ink)
            setTypeface(null, Typeface.BOLD)
        }, LinearLayout.LayoutParams(0, -2, 1f))
        connPill = TextView(this).apply {
            text = "● Checking…"
            textSize = 12f
            setTypeface(null, Typeface.BOLD)
            setPadding(dp(10), dp(5), dp(10), dp(5))
            background = roundRect(offBg, 20)
            setTextColor(offText)
        }
        header.addView(connPill)
        root.addView(header)
        root.addView(View(this).apply { setBackgroundColor(border) }, LinearLayout.LayoutParams(-1, dp(1)))

        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(14), dp(14), dp(28))
        }

        fun card(): LinearLayout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundRect(cardBg, 16, border, 1)
            setPadding(dp(16), dp(14), dp(16), dp(14))
        }

        fun addCard(view: View, bottomDp: Int = 12) {
            content.addView(view, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(bottomDp) })
        }

        fun infoRow(parent: LinearLayout, label: String): TextView {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(3), 0, dp(3))
            }
            row.addView(TextView(this).apply {
                text = label
                textSize = 13f
                setTextColor(muted)
            }, LinearLayout.LayoutParams(dp(102), -2))
            val value = TextView(this).apply {
                textSize = 13f
                setTextColor(ink)
                setTypeface(null, Typeface.BOLD)
            }
            row.addView(value, LinearLayout.LayoutParams(0, -2, 1f))
            parent.addView(row)
            return value
        }

        // 1. Live Status Card
        val statusCard = card()
        statusCard.addView(TextView(this).apply {
            text = "LIVE STATUS"
            textSize = 11f
            letterSpacing = 0.08f
            setTextColor(muted)
            setTypeface(null, Typeface.BOLD)
            setPadding(0, 0, 0, dp(6))
        })
        pairText = infoRow(statusCard, "Pairing")
        networkText = infoRow(statusCard, "Network")
        lastContactText = infoRow(statusCard, "Last contact")
        queuedText = infoRow(statusCard, "Laptop queue")

        statusCard.addView(View(this).apply { setBackgroundColor(border) }, LinearLayout.LayoutParams(-1, dp(1)).apply {
            topMargin = dp(10); bottomMargin = dp(10)
        })

        aiProgressText = TextView(this).apply {
            text = "Laptop AI: —"
            textSize = 13f
            setTextColor(ink)
            setTypeface(null, Typeface.BOLD)
        }
        statusCard.addView(aiProgressText)
        aiProgressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 0
        }
        statusCard.addView(aiProgressBar, LinearLayout.LayoutParams(-1, dp(8)).apply {
            topMargin = dp(6); bottomMargin = dp(4)
        })
        aiStateText = TextView(this).apply {
            text = "Checking laptop status…"
            textSize = 12f
            setTextColor(muted)
        }
        statusCard.addView(aiStateText)

        // Now Doing Banner
        val activityBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundRect(bg, 12)
            setPadding(dp(12), dp(10), dp(12), dp(10))
        }
        activityBox.addView(TextView(this).apply {
            text = "NOW DOING"
            textSize = 10f
            letterSpacing = 0.08f
            setTextColor(muted)
            setTypeface(null, Typeface.BOLD)
        })
        activityText = TextView(this).apply {
            text = "Idle — ready"
            textSize = 14f
            setTextColor(ink)
            setTypeface(null, Typeface.BOLD)
            setPadding(0, dp(2), 0, 0)
        }
        activityBox.addView(activityText)
        errorText = TextView(this).apply {
            textSize = 12f
            setTextColor(dangerText)
            visibility = View.GONE
            setPadding(0, dp(4), 0, 0)
        }
        activityBox.addView(errorText)
        statusCard.addView(activityBox, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        addCard(statusCard)

        // 2. Primary Start / Stop Controls
        val controlsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        startBtn = Button(this).apply {
            text = "▶  Start / Sync"
            isAllCaps = false
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = roundRect(accent, 14)
            minHeight = dp(52)
            setOnClickListener {
                maybeAskNotificationPermission()
                LiveSyncService.startSync(this@MainActivity)
            }
        }
        stopBtn = Button(this).apply {
            text = "■  Stop"
            isAllCaps = false
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(dangerText)
            background = roundRect(dangerBg, 14)
            minHeight = dp(52)
            setOnClickListener {
                LiveSyncService.stopSync(this@MainActivity)
            }
        }
        controlsRow.addView(startBtn, LinearLayout.LayoutParams(0, -2, 1.35f).apply { marginEnd = dp(8) })
        controlsRow.addView(stopBtn, LinearLayout.LayoutParams(0, -2, 1f))
        addCard(controlsRow, 8)

        val refreshBtn = Button(this).apply {
            text = "↻  Refresh status now"
            isAllCaps = false
            textSize = 14f
            setTextColor(ink)
            background = roundRect(cardBg, 12, border, 1)
            minHeight = dp(44)
            setOnClickListener { refreshStatusAsync(manual = true) }
        }
        addCard(refreshBtn, 14)

        // 2b. Trash Queue Card (shown whenever laptop queues unwanted items for Android Trash)
        trashCard = card().apply {
            background = roundRect(Color.rgb(255, 245, 245), 16, Color.rgb(245, 194, 199), 1)
            visibility = View.GONE
        }
        trashTitleText = TextView(this).apply {
            text = "Unwanted items ready for Trash"
            textSize = 14f
            setTextColor(dangerText)
            setTypeface(null, Typeface.BOLD)
        }
        trashCard.addView(trashTitleText)
        trashCard.addView(TextView(this).apply {
            text = "Opens Android's Recycle Bin prompt (recoverable 30 days). Nothing deletes permanently."
            textSize = 12f
            setTextColor(muted)
            setPadding(0, dp(3), 0, dp(10))
        })
        trashBtn = Button(this).apply {
            text = "Review & Move to Trash"
            isAllCaps = false
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = roundRect(dangerText, 12)
            minHeight = dp(46)
            setOnClickListener { startTrashReview() }
        }
        trashCard.addView(trashBtn, LinearLayout.LayoutParams(-1, -2))
        addCard(trashCard, 14)

        // 3. Simple Settings Card
        val settingsCard = card()
        settingsCard.addView(TextView(this).apply {
            text = "SETTINGS"
            textSize = 11f
            letterSpacing = 0.08f
            setTextColor(muted)
            setTypeface(null, Typeface.BOLD)
            setPadding(0, 0, 0, dp(6))
        })

        fun switchRow(title: String, subtitle: String, checked: Boolean, onChange: (Boolean) -> Unit): Switch {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, dp(6), 0, dp(6))
            }
            val labels = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            labels.addView(TextView(this).apply {
                text = title; textSize = 14f; setTextColor(ink); setTypeface(null, Typeface.BOLD)
            })
            labels.addView(TextView(this).apply {
                text = subtitle; textSize = 12f; setTextColor(muted)
            })
            val sw = Switch(this).apply {
                isChecked = checked
                setOnCheckedChangeListener { _, isChecked -> onChange(isChecked) }
            }
            row.addView(labels, LinearLayout.LayoutParams(0, -2, 1f).apply { marginEnd = dp(8) })
            row.addView(sw)
            settingsCard.addView(row)
            return sw
        }

        mobileDataSwitch = switchRow(
            "Allow mobile data",
            "Use Tailscale on 4G/5G when you're outside",
            CameraScanner.allowMobileData(this)
        ) { allow ->
            CameraScanner.setAllowMobileData(this, allow)
            // Update scheduled background poll constraints if enabled
            if (isAutoPollEnabled()) {
                scheduleAutoPoll()
            }
            renderSnapshot(SyncState.current)
        }

        settingsCard.addView(View(this).apply { setBackgroundColor(border) }, LinearLayout.LayoutParams(-1, dp(1)).apply {
            topMargin = dp(4); bottomMargin = dp(4)
        })

        switchRow(
            "Auto-send new photos & videos",
            "Detects unseen items automatically when you tap Start or on auto-check",
            CameraScanner.autoSyncNew(this)
        ) { enabled ->
            CameraScanner.setAutoSyncNew(this, enabled)
            SyncState.update(this) {
                it.copy(activity = if (enabled) "Auto-send new media enabled" else "Auto-send new media turned off")
            }
        }

        settingsCard.addView(View(this).apply { setBackgroundColor(border) }, LinearLayout.LayoutParams(-1, dp(1)).apply {
            topMargin = dp(4); bottomMargin = dp(4)
        })

        autoPollSwitch = switchRow(
            "Auto-check every 15 min",
            "Checks laptop automatically — no charging required",
            isAutoPollEnabled()
        ) { enabled ->
            if (enabled) {
                if (try { PairingStore.load(this) == null } catch (_: Exception) { true }) {
                    autoPollSwitch.isChecked = false
                    SyncState.update { it.copy(activity = "Pair with the laptop first") }
                    return@switchRow
                }
                scheduleAutoPoll()
                getSharedPreferences("phone_media", MODE_PRIVATE).edit().putBoolean("auto_poll_enabled", true).apply()
                SyncState.update(this) { it.copy(activity = "Auto-check enabled (every 15 min, no charging needed)") }
            } else {
                WorkManager.getInstance(this).cancelUniqueWork("phone-media-remote-poll")
                getSharedPreferences("phone_media", MODE_PRIVATE).edit().putBoolean("auto_poll_enabled", false).apply()
                SyncState.update(this) { it.copy(activity = "Auto-check turned off") }
            }
        }
        addCard(settingsCard, 14)

        // Helper for collapsible sections
        fun section(title: String, detail: String, open: Boolean = false, fill: (LinearLayout) -> Unit) {
            val wrap = card()
            val body = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                visibility = if (open) View.VISIBLE else View.GONE
                setPadding(0, dp(8), 0, 0)
            }
            val headerRow = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            val indicator = TextView(this).apply {
                text = if (open) "−" else "+"
                textSize = 18f
                setTextColor(accent)
                setTypeface(null, Typeface.BOLD)
                setPadding(dp(8), 0, 0, 0)
            }
            val titleCol = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            titleCol.addView(TextView(this).apply {
                text = title; textSize = 15f; setTextColor(ink); setTypeface(null, Typeface.BOLD)
            })
            titleCol.addView(TextView(this).apply {
                text = detail; textSize = 12f; setTextColor(muted)
            })
            headerRow.addView(titleCol, LinearLayout.LayoutParams(0, -2, 1f))
            headerRow.addView(indicator)
            headerRow.setOnClickListener {
                val expand = body.visibility != View.VISIBLE
                body.visibility = if (expand) View.VISIBLE else View.GONE
                indicator.text = if (expand) "−" else "+"
            }
            wrap.addView(headerRow)
            fill(body)
            wrap.addView(body)
            addCard(wrap, 10)
        }

        fun secondaryButton(parent: LinearLayout, label: String, danger: Boolean = false, onClick: () -> Unit): Button {
            val b = Button(this).apply {
                text = label
                isAllCaps = false
                textSize = 14f
                minHeight = dp(44)
                setTextColor(if (danger) dangerText else ink)
                background = roundRect(if (danger) dangerBg else bg, 10)
                setPadding(dp(12), dp(8), dp(12), dp(8))
                setOnClickListener { onClick() }
            }
            parent.addView(b, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })
            return b
        }

        // 4. Media Access Section
        section("Media access & permissions", "Grant access so the app can read photos & videos") { body ->
            accessBadge = TextView(this).apply {
                textSize = 13f
                setPadding(0, 0, 0, dp(8))
            }
            body.addView(accessBadge)
            secondaryButton(body, "Choose photo & video access") { requestMediaAccess() }
            secondaryButton(body, "Enable automatic Camera previews (6h)") {
                if (!CameraScanner.hasAccess(this)) {
                    SyncState.update { it.copy(activity = "Grant media access first") }
                    return@secondaryButton
                }
                if (try { PairingStore.load(this) == null } catch (_: Exception) { true }) {
                    SyncState.update { it.copy(activity = "Pair with laptop first") }
                    return@secondaryButton
                }
                val work = PeriodicWorkRequest.Builder(CameraSyncWorker::class.java, 6, TimeUnit.HOURS)
                    .setConstraints(CameraScanner.workConstraints(this)).build()
                WorkManager.getInstance(this).enqueueUniquePeriodicWork(
                    "phone-media-camera-sync", ExistingPeriodicWorkPolicy.UPDATE, work
                )
                SyncState.update(this) { it.copy(activity = "Automatic Camera previews enabled (every 6h)") }
            }
            secondaryButton(body, "Pause automatic Camera previews") {
                WorkManager.getInstance(this).cancelUniqueWork("phone-media-camera-sync")
                SyncState.update(this) { it.copy(activity = "Automatic Camera previews paused") }
            }
        }

        // 5. Manual File Tools Section
        manualStatus = TextView(this).apply {
            text = if (selected.isEmpty()) "No files selected." else "${selected.size} file(s) selected."
            textSize = 12f
            setTextColor(muted)
            setPadding(0, 0, 0, dp(8))
        }
        section("Pick specific photos or videos", "Manual bundles, one-time transfer, or hash check") { body ->
            body.addView(manualStatus)
            secondaryButton(body, "Choose photos and videos") {
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "*/*"
                    putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("image/*", "video/*"))
                    putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                }
                startActivityForResult(intent, 1)
            }
            secondaryButton(body, "Save preview bundle (.zip)") {
                if (selected.isEmpty()) { manualStatus.text = "Choose media first."; return@secondaryButton }
                startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "application/zip"
                    putExtra(Intent.EXTRA_TITLE, "phone-media-preview.zip")
                }, 2)
            }
            secondaryButton(body, "Compare selected files by hash") {
                runHashComparison()
            }
            secondaryButton(body, "Stop hash comparison") {
                hashingCancelled = true
                manualStatus.text = "Stopping hash comparison…"
            }
            secondaryButton(body, "Send selected previews (one-time code)") {
                sendSelectedWithCode(address, fingerprint, code)
            }
            secondaryButton(body, "Send one selected original (one-time code)") {
                sendOriginalWithCode(address, fingerprint, code)
            }
        }

        // 6. Pairing & Reset Section
        section("Laptop pairing & reset", "Pair once using the laptop's link or code", open = pairingOpen) { body ->
            for (field in listOf(address, fingerprint, code)) {
                field.apply {
                    textSize = 13f
                    setSingleLine(true)
                    setTextColor(ink)
                    setHintTextColor(muted)
                    background = roundRect(bg, 10, border, 1)
                    setPadding(dp(12), dp(10), dp(12), dp(10))
                }
                body.addView(field, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })
            }
            secondaryButton(body, "Pair with laptop") {
                val host = address.text.toString().trim().removePrefix("https://").trimEnd('/')
                val pin = fingerprint.text.toString().trim().lowercase()
                val token = code.text.toString().trim()
                if (!host.matches(Regex("[0-9.]+:[0-9]{1,5}")) ||
                    !pin.matches(Regex("[a-f0-9]{64}")) || token.length < 32
                ) {
                    SyncState.update { it.copy(activity = "Enter host:port, SHA-256 fingerprint and code") }
                    return@secondaryButton
                }
                AlertDialog.Builder(this)
                    .setMessage("Pair with $host? Originals stay on your phone.")
                    .setPositiveButton("Pair") { _, _ ->
                        SyncState.update { it.copy(checking = true, activity = "Pairing…") }
                        Thread {
                            try {
                                PairedClient.pair(this, host, pin, token)
                                runOnUiThread { code.setText("") }
                                SyncState.update(this) { it.copy(checking = false, activity = "Paired! Checking laptop…") }
                                refreshStatusAsync()
                            } catch (e: Exception) {
                                SyncState.update(this) {
                                    it.copy(checking = false, activity = "Pairing failed", lastError = e.message?.take(120) ?: e.javaClass.simpleName)
                                }
                            }
                        }.start()
                    }.setNegativeButton("Cancel", null).show()
            }
            secondaryButton(body, "Unpair laptop & stop everything", danger = true) {
                AlertDialog.Builder(this)
                    .setMessage("Stop all syncing and remove pairing with the laptop?")
                    .setPositiveButton("Unpair") { _, _ ->
                        LiveSyncService.stopSync(this)
                        WorkManager.getInstance(this).cancelUniqueWork("phone-media-camera-sync")
                        WorkManager.getInstance(this).cancelUniqueWork("phone-media-remote-poll")
                        getSharedPreferences("phone_media", MODE_PRIVATE).edit().putBoolean("auto_poll_enabled", false).apply()
                        autoPollSwitch.isChecked = false
                        Thread {
                            try { PairedClient.unpair(this) } catch (_: Exception) {
                                try { PairingStore.clear(this) } catch (_: Exception) {}
                            }
                            SyncState.update(this) {
                                SyncState.Snapshot(activity = "Unpaired from laptop")
                            }
                        }.start()
                    }.setNegativeButton("Cancel", null).show()
            }
        }

        root.addView(ScrollView(this).apply {
            isFillViewport = true
            isVerticalScrollBarEnabled = true
            addView(content)
        }, LinearLayout.LayoutParams(-1, 0, 1f))

        window.statusBarColor = Color.WHITE
        window.navigationBarColor = bg
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        setContentView(root)
        root.requestApplyInsets()
        updatePermissionUi()
    }

    private fun isAutoPollEnabled(): Boolean =
        getSharedPreferences("phone_media", MODE_PRIVATE).getBoolean("auto_poll_enabled", false)

    private fun scheduleAutoPoll() {
        val work = PeriodicWorkRequest.Builder(RemotePollWorker::class.java, 15, TimeUnit.MINUTES)
            .setConstraints(CameraScanner.workConstraints(this))
            .build()
        WorkManager.getInstance(this).enqueueUniquePeriodicWork(
            "phone-media-remote-poll", ExistingPeriodicWorkPolicy.UPDATE, work
        )
    }

    private fun maybeAskNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33 && !askedNotifPermission &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            askedNotifPermission = true
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 10)
        }
    }

    private fun updatePermissionUi() {
        if (!::accessBadge.isInitialized) return
        val ok = CameraScanner.hasAccess(this)
        accessBadge.text = if (ok) "Photo & video access: Granted ✓" else "Photo & video access: Not granted yet"
        accessBadge.setTextColor(if (ok) okText else warnText)
    }

    private fun refreshStatusAsync(manual: Boolean = false) {
        if (refreshInFlight) return
        val pairing = try { PairingStore.load(this) } catch (_: Exception) { null }
        if (pairing == null) {
            SyncState.update { it.copy(connected = false, checking = false) }
            return
        }
        if (!CameraScanner.isNetworkAllowed(this) && !PairedClient.usbTunnelReachable(this)) {
            if (manual) {
                val msg = if (CameraScanner.allowMobileData(this)) "No internet or USB ADB connection"
                else "On mobile data — turn on 'Allow mobile data' or plug in USB"
                SyncState.update { it.copy(connected = false, checking = false, activity = msg, lastError = null) }
            } else {
                renderSnapshot(SyncState.current)
            }
            return
        }
        refreshInFlight = true
        if (manual) SyncState.update { it.copy(checking = true, activity = "Checking laptop…", lastError = null) }
        Thread {
            try {
                val json = PairedClient.fetchStatus(this)
                SyncState.saveStatusJson(this, json)
                if (manual && !SyncState.current.running) {
                    SyncState.update { it.copy(checking = false, activity = "Connected to laptop ✓") }
                } else {
                    SyncState.update { it.copy(checking = false) }
                }
            } catch (e: Exception) {
                val msg = if (e.javaClass.simpleName.contains("SocketTimeout") || e.javaClass.simpleName.contains("Connect"))
                    "Laptop unreachable — check Tailscale is ON"
                else (e.message?.take(100) ?: e.javaClass.simpleName)
                SyncState.update {
                    it.copy(
                        checking = false,
                        connected = false,
                        lastError = if (manual || it.lastContactMs == 0L) msg else it.lastError,
                        activity = if (manual && !it.running) "Can't reach laptop" else it.activity,
                    )
                }
            } finally {
                refreshInFlight = false
            }
        }.start()
    }

    private fun formatAgo(ms: Long): String {
        if (ms <= 0L) return "Never"
        val sec = ((System.currentTimeMillis() - ms) / 1000L).coerceAtLeast(0L)
        return when {
            sec < 10 -> "Just now"
            sec < 60 -> "${sec}s ago"
            sec < 3600 -> "${sec / 60}m ago"
            sec < 86400 -> "${sec / 3600}h ago"
            else -> "${sec / 86400}d ago"
        }
    }

    private fun renderSnapshot(snap: SyncState.Snapshot) {
        if (!::connPill.isInitialized) return
        val pairing = try { PairingStore.load(this) } catch (_: Exception) { null }
        val paired = pairing != null

        // Top pill
        when {
            !paired -> {
                connPill.text = "● Not paired"
                connPill.background = roundRect(offBg, 20)
                connPill.setTextColor(offText)
            }
            snap.running -> {
                connPill.text = "● Syncing…"
                connPill.background = roundRect(warnBg, 20)
                connPill.setTextColor(warnText)
            }
            snap.connected -> {
                connPill.text = if (snap.transport.isNotEmpty()) "● ${snap.transport}" else "● Connected"
                connPill.background = roundRect(okBg, 20)
                connPill.setTextColor(okText)
            }
            snap.checking -> {
                connPill.text = "● Checking…"
                connPill.background = roundRect(warnBg, 20)
                connPill.setTextColor(warnText)
            }
            else -> {
                connPill.text = "● Offline"
                connPill.background = roundRect(dangerBg, 20)
                connPill.setTextColor(dangerText)
            }
        }

        pairText.text = if (paired) "Paired ✓  (${pairing!!.host})" else "Not paired"
        pairText.setTextColor(if (paired) okText else dangerText)

        networkText.text = if (snap.connected && snap.transport == "USB ADB")
            "USB ADB cable (fastest)"
        else
            CameraScanner.networkLabel(this) + (if (snap.connected && snap.transport.isNotEmpty()) " · ${snap.transport}" else "")
        lastContactText.text = formatAgo(snap.lastContactMs)

        queuedText.text = when {
            snap.queuedWorkCount > 0 && snap.nextAction == "scan_all" -> "${snap.queuedWorkCount} folder scan ready"
            snap.queuedWorkCount > 0 && snap.nextAction == "scan_camera" -> "${snap.queuedWorkCount} Camera scan ready"
            snap.queuedWorkCount > 0 && snap.nextAction == "original_item" -> "${snap.queuedWorkCount} original requested"
            snap.queuedWorkCount > 0 -> "${snap.queuedWorkCount} task(s) waiting"
            CameraScanner.autoSyncNew(this) -> "Auto-detect new media ON"
            else -> "Nothing waiting"
        }
        queuedText.setTextColor(if (snap.queuedWorkCount > 0 || CameraScanner.autoSyncNew(this)) accent else ink)

        if (snap.indexed > 0) {
            val pct = ((snap.analysed.toLong() * 100L) / snap.indexed.toLong()).toInt().coerceIn(0, 100)
            aiProgressText.text = "Laptop AI: ${snap.analysed} / ${snap.indexed} analysed ($pct%)"
            aiProgressBar.progress = pct
            val stateNice = when (snap.reviewState) {
                "analysing" -> "Analysing now"
                "waiting" -> "Waiting for phone previews"
                "complete" -> "Complete"
                "paused" -> "Paused"
                else -> snap.reviewState.replaceFirstChar { it.uppercase() }
            }
            val msg = if (snap.reviewMessage.isNotEmpty()) " — ${snap.reviewMessage}" else ""
            aiStateText.text = "$stateNice$msg"
        } else {
            aiProgressText.text = "Laptop AI: ${if (paired) "Waiting for status…" else "Pair to see status"}"
            aiProgressBar.progress = 0
            aiStateText.text = if (snap.catalogueAssets > 0) "${snap.catalogueAssets} preview(s) received from this phone" else "No previews synced yet from this pairing"
        }

        activityText.text = snap.activity
        if (!snap.lastError.isNullOrEmpty()) {
            errorText.text = snap.lastError
            errorText.visibility = View.VISIBLE
        } else {
            errorText.visibility = View.GONE
        }

        startBtn.text = if (snap.running) "●  Syncing…" else "▶  Start / Sync"
        startBtn.alpha = if (snap.running) 0.75f else 1f
        stopBtn.alpha = if (snap.running || snap.queuedWorkCount > 0) 1f else 0.75f

        if (::trashCard.isInitialized) {
            if (snap.trashQueuedCount > 0) {
                trashCard.visibility = View.VISIBLE
                trashTitleText.text = "${snap.trashQueuedCount} unwanted item(s) ready for Trash"
                trashBtn.text = if (snap.trashQueuedCount > 50)
                    "Move next 50 to Trash (${snap.trashQueuedCount} queued)"
                else
                    "Move ${snap.trashQueuedCount} to Trash"
            } else {
                trashCard.visibility = View.GONE
            }
        }
    }

    private fun startTrashReview() {
        if (Build.VERSION.SDK_INT < 30) {
            SyncState.update { it.copy(activity = "Android Trash request requires Android 11+") }
            return
        }
        if (!CameraScanner.hasAccess(this)) {
            SyncState.update { it.copy(activity = "Grant photo & video access first to move items to Trash") }
            return
        }
        trashBtn.isEnabled = false
        SyncState.update { it.copy(activity = "Loading unwanted list from laptop…", lastError = null) }
        Thread {
            try {
                val res = PairedClient.fetchTrashQueue(this)
                val arr = res.optJSONArray("items") ?: JSONArray()
                val uris = mutableListOf<Uri>()
                val matched = mutableListOf<Pair<String, String>>()
                val missing = mutableListOf<Pair<String, String>>()
                for (i in 0 until arr.length()) {
                    val obj = arr.getJSONObject(i)
                    val mid = obj.getString("media_id")
                    val rev = obj.getString("revision")
                    val sz = obj.getLong("size")
                    val uri = try { CameraScanner.findRequestedPreview(this, mid, rev, sz) } catch (_: Exception) { null }
                    if (uri != null) {
                        uris.add(uri)
                        matched.add(mid to rev)
                    } else {
                        missing.add(mid to rev)
                    }
                }
                if (uris.isEmpty()) {
                    if (missing.isNotEmpty()) {
                        val mArr = JSONArray()
                        missing.forEach { (mid, rev) -> mArr.put(JSONObject().put("media_id", mid).put("revision", rev)) }
                        val confirmRes = PairedClient.confirmTrash(this, JSONArray(), mArr)
                        val rem = confirmRes.optInt("remaining_queued", 0)
                        SyncState.update(this) {
                            it.copy(trashQueuedCount = rem, activity = "${missing.size} queued item(s) already missing on phone")
                        }
                    } else {
                        SyncState.update(this) { it.copy(trashQueuedCount = 0, activity = "No unwanted items waiting for Trash") }
                    }
                    runOnUiThread { trashBtn.isEnabled = true }
                    return@Thread
                }
                pendingTrashMatched = matched
                pendingTrashMissing = missing
                val pi = MediaStore.createTrashRequest(contentResolver, uris, true)
                runOnUiThread {
                    trashBtn.isEnabled = true
                    try {
                        startIntentSenderForResult(pi.intentSender, REQ_TRASH, null, 0, 0, 0)
                    } catch (e: Exception) {
                        SyncState.update(this) { it.copy(activity = "Could not open Trash prompt", lastError = e.message?.take(120)) }
                    }
                }
            } catch (e: Exception) {
                runOnUiThread { trashBtn.isEnabled = true }
                SyncState.update(this) {
                    it.copy(activity = "Could not load Trash queue", lastError = e.message?.take(120) ?: e.javaClass.simpleName)
                }
            }
        }.start()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        updatePermissionUi()
    }

    @Deprecated("Legacy picker works across supported Android versions")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_TRASH) {
            val matched = pendingTrashMatched
            val missing = pendingTrashMissing
            pendingTrashMatched = emptyList()
            pendingTrashMissing = emptyList()
            if (resultCode != RESULT_OK) {
                SyncState.update(this) { it.copy(activity = "Trash cancelled — nothing was removed") }
                return
            }
            SyncState.update(this) { it.copy(activity = "Confirming ${matched.size} item(s) moved to Trash…") }
            Thread {
                try {
                    val tArr = JSONArray()
                    matched.forEach { (mid, rev) -> tArr.put(JSONObject().put("media_id", mid).put("revision", rev)) }
                    val mArr = JSONArray()
                    missing.forEach { (mid, rev) -> mArr.put(JSONObject().put("media_id", mid).put("revision", rev)) }
                    val res = PairedClient.confirmTrash(this, tArr, mArr)
                    val rem = res.optInt("remaining_queued", 0)
                    val msg = if (rem > 0)
                        "Moved ${matched.size} to Trash! Tap again for next batch ($rem left)"
                    else
                        "Moved ${matched.size} item(s) to Phone Trash (30-day recovery)"
                    SyncState.update(this) { it.copy(trashQueuedCount = rem, activity = msg, lastError = null) }
                    refreshStatusAsync()
                } catch (e: Exception) {
                    SyncState.update(this) {
                        it.copy(activity = "Moved to Trash, laptop confirm failed", lastError = e.message?.take(120))
                    }
                }
            }.start()
            return
        }
        if (resultCode != RESULT_OK || data == null) return
        if (requestCode == 1) {
            selected.clear()
            selectedRevisions.clear()
            pendingCheckpoint = null
            data.clipData?.let { clips -> for (i in 0 until clips.itemCount) selected.add(clips.getItemAt(i).uri) }
            if (selected.isEmpty()) data.data?.let { selected.add(it) }
            manualStatus.text = "${selected.size} file(s) selected."
        } else if (requestCode == 2) {
            val destination = data.data ?: return
            val inputs = selected.toList()
            if (inputs.size > 50) { manualStatus.text = "Choose up to 50 items per bundle."; return }
            manualStatus.text = "Saving preview bundle…"
            Thread {
                try {
                    val output = contentResolver.openOutputStream(destination) ?: error("Cannot open destination")
                    output.use { createBundle(it, inputs) }
                    runOnUiThread { manualStatus.text = "Preview bundle saved. Originals untouched." }
                } catch (_: Exception) {
                    runOnUiThread { manualStatus.text = "Could not save bundle. Try again." }
                }
            }.start()
        }
    }

    private fun requestMediaAccess() {
        val permissions = if (Build.VERSION.SDK_INT >= 34) arrayOf(
            "android.permission.READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_VIDEO",
            "android.permission.READ_MEDIA_VISUAL_USER_SELECTED"
        ) else if (Build.VERSION.SDK_INT >= 33) arrayOf(
            "android.permission.READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_VIDEO"
        ) else arrayOf(android.Manifest.permission.READ_EXTERNAL_STORAGE)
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

    private fun runHashComparison() {
        if (hashingInProgress) { manualStatus.text = "Hash comparison already running."; return }
        if (selected.isEmpty() || selected.size > 50) {
            manualStatus.text = "Choose 1 to 50 files first."
            return
        }
        if (checkSelfPermission(android.Manifest.permission.ACCESS_MEDIA_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            requestOriginalAccess()
            return
        }
        val inputs = selected.toList()
        AlertDialog.Builder(this)
            .setMessage("Compare SHA-256 hashes of ${inputs.size} file(s)? No originals are sent.")
            .setPositiveButton("Compare") { _, _ ->
                hashingCancelled = false
                hashingInProgress = true
                manualStatus.text = "Comparing files…"
                Thread {
                    try {
                        val records = JSONArray()
                        inputs.forEach { uri ->
                            if (hashingCancelled) error("Stopped")
                            val revision = MediaIdentity.revision(this, uri) ?: error("Revision unavailable")
                            val media = MediaIdentity.mediaUri(this, uri) ?: error("Media unavailable")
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
                            } ?: error("Cannot open file")
                            check(MediaIdentity.revision(this, uri) == revision)
                            records.put(
                                JSONObject()
                                    .put("id", MediaIdentity.assetId(this, uri))
                                    .put("revision", revision)
                                    .put("sha256", digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) })
                            )
                        }
                        if (hashingCancelled) error("Stopped")
                        PairedClient.sendHashes(this, records)
                        runOnUiThread { manualStatus.text = "Hashes recorded on laptop." }
                    } catch (_: Exception) {
                        runOnUiThread { manualStatus.text = "Hash comparison stopped or failed." }
                    } finally {
                        hashingInProgress = false
                    }
                }.start()
            }.setNegativeButton("Cancel", null).show()
    }

    private fun sendSelectedWithCode(address: EditText, fingerprint: EditText, code: EditText) {
        if (selected.isEmpty()) { manualStatus.text = "Choose media first."; return }
        val host = address.text.toString().trim().removePrefix("https://").trimEnd('/')
        val pin = fingerprint.text.toString().trim().lowercase()
        val token = code.text.toString().trim()
        if (!host.matches(Regex("[0-9.]+:[0-9]{1,5}")) || !pin.matches(Regex("[a-f0-9]{64}")) || token.length < 32) {
            manualStatus.text = "Enter host, fingerprint and one-time code under Pairing."
            return
        }
        val inputs = selected.toList()
        if (inputs.size > 50 || cacheDir.usableSpace < 250_000_000L) {
            manualStatus.text = "Choose up to 50 items and free 250 MB."
            return
        }
        manualStatus.text = "Sending selected previews…"
        Thread {
            val tmp = File.createTempFile("phone-previews-", ".zip", cacheDir)
            try {
                tmp.outputStream().use { createBundle(it, inputs) }
                sendBundle(host, pin, token, tmp)
                runOnUiThread { code.setText(""); manualStatus.text = "Selected previews sent." }
            } catch (_: Exception) {
                runOnUiThread { manualStatus.text = "Transfer failed. Check session details." }
            } finally {
                tmp.delete()
            }
        }.start()
    }

    private fun sendOriginalWithCode(address: EditText, fingerprint: EditText, code: EditText) {
        if (selected.size != 1) { manualStatus.text = "Choose exactly 1 item."; return }
        val uri = selected.single()
        val revision = selectedRevisions[uri] ?: MediaIdentity.revision(this, uri)
        if (revision == null) { manualStatus.text = "Cannot verify file revision."; return }
        val host = address.text.toString().trim().removePrefix("https://").trimEnd('/')
        val pin = fingerprint.text.toString().trim().lowercase()
        val token = code.text.toString().trim()
        if (!host.matches(Regex("[0-9.]+:[0-9]{1,5}")) || !pin.matches(Regex("[a-f0-9]{64}")) || token.length < 32) {
            manualStatus.text = "Enter host, fingerprint and one-time code under Pairing."
            return
        }
        if (checkSelfPermission(android.Manifest.permission.ACCESS_MEDIA_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            requestOriginalAccess()
            return
        }
        AlertDialog.Builder(this)
            .setMessage("Send the selected original file to the laptop? Phone copy stays unchanged.")
            .setPositiveButton("Send") { _, _ ->
                manualStatus.text = "Sending original…"
                Thread {
                    try {
                        sendOriginal(host, pin, token, uri, revision)
                        runOnUiThread { code.setText(""); manualStatus.text = "Original sent." }
                    } catch (_: Exception) {
                        runOnUiThread { manualStatus.text = "Original transfer failed." }
                    }
                }.start()
            }.setNegativeButton("Cancel", null).show()
    }

    private fun openOriginalStream(original: Uri): InputStream? {
        if (Build.VERSION.SDK_INT < 31) return contentResolver.openInputStream(original)
        val options = Bundle().apply { putBoolean(MediaStore.EXTRA_ACCEPT_ORIGINAL_MEDIA_FORMAT, true) }
        val mime = contentResolver.getType(original) ?: "application/octet-stream"
        return contentResolver.openTypedAssetFileDescriptor(original, mime, options)?.createInputStream()
    }

    private fun sendBundle(host: String, pin: String, token: String, file: File) {
        val connection = PinnedConnection.openPinned(host, pin, "/preview-bundle")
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
        require(MediaIdentity.revision(this, selectedUri) == revision)
        val mediaUri = MediaIdentity.mediaUri(this, selectedUri) ?: error("Original unavailable")
        val original = MediaStore.setRequireOriginal(mediaUri)
        val digest = MessageDigest.getInstance("SHA-256")
        var length = 0L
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
        val checksum = digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
        val identity = MediaIdentity.assetId(this, selectedUri)
        val connection = PinnedConnection.openPinned(host, pin, "/original")
        try {
            connection.setFixedLengthStreamingMode(length)
            connection.setRequestProperty("X-Phone-Code", token)
            connection.setRequestProperty("X-Device", deviceId)
            connection.setRequestProperty("X-Volume", "selection")
            connection.setRequestProperty("X-Media-Id", identity)
            connection.setRequestProperty("X-Revision", revision)
            connection.setRequestProperty("X-Original-SHA256", checksum)
            connection.outputStream.use { output ->
                openOriginalStream(original)?.use { input -> input.copyTo(output) } ?: error("Cannot reopen original")
            }
            if (connection.responseCode != 200) error("Original transfer rejected")
            connection.inputStream.close()
        } finally { connection.disconnect() }
    }

    private fun createBundle(output: OutputStream, inputs: List<Uri>) {
        val writer = PreviewBundleWriter(this, deviceId)
        writer.createBundle(output, inputs)
        selectedRevisions.putAll(writer.selectedRevisions)
    }
}
