# Social Media Content Studio

A **local-first, privacy-respecting Windows studio** for turning everyday phone photos and videos into near-final, publishable vertical Reels (`1080×1920`, 30 fps) — paired with a custom **Android companion app** over **Tailscale** for wireless preview syncing, **local AI Smart Review** (SigLIP 2), **sequential Undo**, and **safe Android Trash cleanup**.

Everything runs locally on your machine using **FastAPI**, **n8n**, **FFmpeg**, **Ollama**, and **ONNX Runtime** — no automatic posting, no silent phone deletions, and no paid video-generation APIs required. Designed to be **assistant-agnostic** across Codex, Antigravity, and connected Gemini.

---

## Architecture

```mermaid
flowchart LR
    subgraph Phone["Android Phone (Companion v0.7)"]
        App["Phone Media Companion\n(LiveSyncService, 1-by-1 sync,\nmobile data + no charging)"]
        Idx["camera-scan.sqlite\n(4-part MediaStore stamp)"]
        Trash["Android Trash Dialog\n(MediaStore.createTrashRequest)"]
        App --- Idx
        App --- Trash
    end

    subgraph Laptop["Windows Laptop"]
        Rx["paired_receiver.py\nTLS + cert pin · :8768"]
        Worker["Studio Worker (FastAPI)\nDashboard + Renderer · :8765"]
        N8N["n8n Workflow Engine\n:5678"]
        Ollama["Ollama Local Vision AI\n:11434"]
        SigLIP["SigLIP 2 ONNX (CPU)\nSmart Review Ranker"]
        DB["Local Metadata (D:\\...)\ncatalogue · smart-ranker · remote-work"]
    end

    App <-->|"Tailscale VPN\nHTTPS pinned TLS"| Rx
    Rx <--> DB
    Worker <--> DB
    Worker <--> SigLIP
    Worker <--> Ollama
    Worker <--> N8N
    N8N --> Worker
```

---

## Core Features

### 1. Wireless Phone Media & Android Companion (`v0.7`)
- **Tailscale-first, works outside on mobile data** — no USB cable or charger required for syncing.
- **One-click QR pairing** on the laptop dashboard (`Pair a Phone (Show QR)`), auto-detecting your Tailscale IPv4 and generating a 5-minute `phonemedia://pair` QR code.
- **Live phone control panel** — real-time connection pill (`Connected` / `Syncing…` / `Offline`), network type, last contact time, laptop AI progress bar, queued tasks, **`▶ Start / Sync`**, **`■ Stop`**, and an ongoing foreground notification with a **Stop** button.
- **1-by-1 streaming auto-sync** — compares each gallery item's `(MediaStore _ID, modified, generation, size)` stamp against local `camera-scan.sqlite`, uploads and stamps one item at a time so progress is instant, **Stop** keeps everything already sent, and unreadable/cloud-only files are skipped individually without aborting a batch.
- **Persistent error messages** — sync errors remain visible across app restarts instead of vanishing behind a generic status line.
- **60s receiver timeout** — tuned for cellular Tailscale relay connections.
- **In-place APK delivery over Tailscale** — one-time download link via `studio/phone_media/apk_delivery.py` when USB is not plugged in.

### 2. Local AI Smart Review & Safe Cleanup
- **SigLIP 2 visual taste ranker** (`studio/phone_media/smart_ranker.py`) — runs locally on CPU with quantized ONNX (`onnx-community/siglip2-base-patch16-224-ONNX`), requiring zero GPU VRAM contention. Learns directly from your **Keep / Protect / Unwanted** clicks with class-balanced L2 logistic regression and reports 5-fold cross-validated accuracy.
- **Actionable views** — `Likely Unwanted`, `Likely Keep`, `Uncertain (teach fastest)`, `Similar Stacks` (near-duplicate cosine clustering), and **`Marked Unwanted`**.
- **Persistent sequential LIFO Undo** — every single click, batch/stack action, and Protect action is recorded in `review_history` inside `catalogue.sqlite`. Click **`↩ Undo (N)`** or press **`Ctrl+Z` / `Cmd+Z`** to step backward in exact reverse order and retrain live.
- **Safe Move to Phone Trash** — from **`Marked Unwanted`**, queue specific items or all unwanted items for Phone Trash. Your phone shows a red **`Move N to Trash`** card that launches Android's official **`MediaStore.createTrashRequest()`** confirmation dialog (typed `Images`/`Video` URIs, batches of 50, **30-day Recycle Bin recovery**). Protected items can never be marked unwanted or queued for Trash.

### 3. Unified Laptop Web Dashboard
- Modern, consistent navigation shell (`studio/phone_media/ui_shell.py`) across:
  - **Overview** (`/phone-media`) — KPI cards, Phone Sync status, AI Scan Progress, Quick Pair QR, folder chips, Local AI tools, and Catalogue search
  - **Smart Review** (`/phone-media/smart-review`) — visual ranking, batch bar, Undo, `Marked Unwanted` → Phone Trash
  - **AI Scan Progress** (`/phone-media/usb-review`) — progress bar, live ETA, category filters, Stop button
  - **Similar** (`/phone-media/similar`), **Dates** (`/phone-media/dates`), **Events** (`/phone-media/events`), **AI Groups** (`/phone-media/ai-groups`), **Technical** (`/phone-media/candidates`)

### 4. Reel-Ready Video Renderer (`1080×1920`, 30 fps)
- Mixed **video + photo** timelines (`.mp4`, `.mov`, `.m4v`, `.mkv`, `.webm`, `.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`, `.heif`).
- **Framing:** `fit` or `fill`.
- **Photo motion:** alternating smooth 1.5× Ken Burns `zoompan` motion.
- **Transitions:** `cut`, fade-to-black (`fade`), or cross-dissolve (`xfade` + `acrossfade`).
- **Titles & burned-in captions:** styled `1080×1920` ASS overlay (`overlays.ass`).
- **Audio polish:** local Windows narration (`System.Speech`), background music looping with fade-out and `sidechaincompress` ducking under narration, and `loudnorm` loudness targeting.
- **Exact preview approval:** exports `final.mp4` only when `--preview-sha256` matches the exact preview fingerprint approved by the user.

---

## Services & Ports

| Service | Default Address | Purpose |
| :--- | :--- | :--- |
| Studio Worker & Dashboard | `http://127.0.0.1:8765` | Web UI, Smart Review, media API, FFmpeg renderer |
| n8n Workflow Engine | `http://127.0.0.1:5678` | Orchestrates edit/review/export workflows |
| Ollama Local AI | `http://127.0.0.1:11434` | Local vision model (`qwen3-vl:4b-instruct`) |
| Paired Phone Receiver | `https://<tailscale-ipv4>:8768` | TLS-pinned HTTPS server for Android companion |
| One-Time APK Delivery | `http://<tailscale-ipv4>:8770/<token>` | Temporary single-download APK link (5 min TTL) |
| Private Editor (optional) | `http://127.0.0.1:8767` | Isolated editor for private phone originals |

---

## Quick Start (Windows)

### Start everything
Run the launcher script (or double-click your **`Start Content Studio`** desktop shortcut):

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\studio\start-all.ps1" -OpenDashboard
```

`studio/start-all.ps1`:
- Sets `STUDIO_PHONE_MEDIA_ENABLED=1` explicitly (ensures `/phone-media` stays enabled after restarts).
- Uses `STUDIO_ROOT` (default `%USERPROFILE%\Documents\n8n\studio-data`), `STUDIO_CONTENT_ROOT` (User env var, fallback `D:\Social Contents`), and `N8N_USER_FOLDER` (default `%USERPROFILE%\Documents\n8n\data`).
- Starts **Studio** (`:8765`), **n8n** (`:5678`), **Ollama** (`:11434`), and the **paired Tailscale receiver** (`:8768`, skipping if already listening).
- Opens `http://127.0.0.1:8765/phone-media` when `-OpenDashboard` is passed.

> **Note:** Make sure **Tailscale** is connected first. The separate background AI scanner (`python -m studio.phone_media.usb_review --paired`) is optional and started independently from `start-all.ps1`.

### Environment Variables

| Variable | Default / Example | Purpose |
| :--- | :--- | :--- |
| `STUDIO_PHONE_MEDIA_ENABLED` | `1` | Mounts `/phone-media` routes in `studio.app` |
| `STUDIO_ROOT` | `%USERPROFILE%\Documents\n8n\studio-data` | Studio job DB, projects, renders |
| `STUDIO_CONTENT_ROOT` | `D:\Social Contents` | Local media, Phone Media metadata, cache, models |
| `N8N_USER_FOLDER` | `%USERPROFILE%\Documents\n8n\data` | Local n8n database & credentials |
| `OLLAMA_HOST` | `127.0.0.1:11434` | Local Ollama endpoint (`OLLAMA_NO_CLOUD=1`) |

---

## Android Companion Setup (`v0.7`)

### Build the APK (outside OneDrive)
OneDrive can lock Gradle's intermediate resource folders inside the repo. Redirect Gradle build outputs to a local temp directory outside OneDrive using an init script:

```kotlin
// build-dir.init.gradle.kts
allprojects {
    layout.buildDirectory.set(file("D:/Social Contents/Phone Media/.Temporary/CompanionBuild-v02/${project.name}"))
}
```

```powershell
$env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr'
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
Set-Location '.\android\phone-companion'
gradle assembleDebug --no-daemon --offline --init-script 'path\to\build-dir.init.gradle.kts'
```

*(Omit `--offline` on the first build if `aapt2` or dependencies are not yet cached.)*

### Install via USB (avoid Samsung Dual App clones!)
On Samsung devices with **Dual Messenger** enabled (`User 95: DUAL_APP`), plain `adb install -r` installs to **all** users and creates a second orange-badged clone icon. Always pass **`--user 0`**:

```powershell
adb install --user 0 -r "D:\Social Contents\Phone Media\.Temporary\CompanionBuild-v02\app\outputs\apk\debug\app-debug.apk"
adb shell am start --user 0 -n studio.phonemedia/.MainActivity
```

To remove an accidental Dual App clone without affecting your main app:

```powershell
adb shell pm uninstall --user 95 studio.phonemedia
```

### Share an APK update wirelessly over Tailscale

```powershell
.\.venv313\Scripts\python.exe -B -m studio.phone_media.apk_delivery `
  --address <tailscale-ipv4> --port 8770 `
  --apk "D:\Social Contents\Phone Media\.Temporary\CompanionBuild-v02\app\outputs\apk\debug\app-debug.apk"
```

Open the printed one-time URL in your phone's browser while Tailscale is on (valid for **5 minutes / 1 download**).

### Pair the phone
1. Open **`http://127.0.0.1:8765/phone-media`**.
2. Click **`Pair a Phone (Show QR)`** under **Paired Phone & Sync**.
3. On your phone (with **Tailscale ON**), scan the QR code with the Camera app → tap the `phonemedia://pair` link → tap **`Pair with laptop`**.

---

## Smart Review & Phone Trash Workflow

1. Sync previews from your phone by tapping **`▶ Start / Sync`** (auto-detects unseen items 1-by-1 across `Camera`, `Screenshots`, `Downloads`, `Messaging`, and `Other`).
2. Open **`http://127.0.0.1:8765/phone-media/smart-review`**.
3. Click **`Index & score cached previews`** to embed new previews locally with SigLIP 2 (model files live in `<STUDIO_CONTENT_ROOT>\Phone Media\Metadata\Models\siglip2-base-patch16-224\`).
4. Review **`Likely Unwanted`**, **`Likely Keep`**, **`Uncertain`**, or **`Similar Stacks`** — use single clicks, checkboxes + sticky batch bar, or **`↩ Undo (N)`** / **`Ctrl+Z`**.
5. Open the **`Marked Unwanted`** tab, double-check items (click **`Keep`** to restore any mistake), then click **`Send ALL unwanted to Phone Trash`** or **`Send selected to Phone Trash`**.
6. On your phone, tap **`Move N to Trash`** (up to 50 per Android confirmation sheet) and confirm on Android's system dialog. Items go to **Recycle Bin / Trash** (30-day recovery), never permanently deleted.

---

## Creating & Exporting a Reel (`studio.project_entry`)

Run from the repository root using `.venv313\Scripts\python.exe`:

```powershell
# 1. Create a project
.\.venv313\Scripts\python.exe -m studio.project_entry create `
  --request-id "reel-001" --title "Weekend Reel" --profile personal --brief "Short vertical recap"

# 2. Register and analyse local videos or photos (max 30 per call)
.\.venv313\Scripts\python.exe -m studio.project_entry prepare "D:\Social Contents\my-trip"

# 3. Optional: list Windows voices & generate local narration verbatim
.\.venv313\Scripts\python.exe -m studio.project_entry voices
.\.venv313\Scripts\python.exe -m studio.project_entry narrate `
  --request-id "nar-001" --voice "Microsoft David Desktop" --text "Your exact script here."

# 4. Submit an edit JSON through the n8n project-edit workflow
.\.venv313\Scripts\python.exe -m studio.project_entry edit <project-id> "D:\Social Contents\edits\reel-001.json"

# 5. Poll status and review the preview + preview_sha256
.\.venv313\Scripts\python.exe -m studio.project_entry status <job-id>

# 6. Export final.mp4 only after approving the exact preview fingerprint
.\.venv313\Scripts\python.exe -m studio.project_entry approve <job-id> --preview-sha256 <sha256>
```

### Example `EditRequest` JSON

```json
{
  "request_id": "reel-001-v1",
  "clips": [
    { "media_id": "<video-uuid>", "start": 0.0, "end": 4.2 },
    { "media_id": "<photo-uuid>", "start": 0.0, "end": 2.5 }
  ],
  "transition": "xfade",
  "transition_duration": 0.35,
  "framing": "fill",
  "photo_motion": true,
  "burn_captions": true,
  "caption_items": [
    { "start": 0.0, "end": 2.5, "text": "Morning coffee stop" }
  ],
  "title_text": "Day Out",
  "title_duration": 2.0,
  "narration_media_id": "<narration-uuid>",
  "narration_start": 0.0,
  "narration_gain": 1.0,
  "source_audio_gain": 0.35,
  "music_media_id": "<music-uuid>",
  "music_gain": 0.18,
  "loudness_target_lufs": -14.0
}
```

### `EditRequest` Reference

| Field | Default | Notes |
| :--- | :--- | :--- |
| `clips` | required | 1–30 clips (`media_id`, `start`, `end` seconds; photos use `0` to duration) |
| `transition` | `"cut"` | `"cut"`, `"fade"` (fade-to-black), or `"xfade"` (cross-dissolve + `acrossfade`) |
| `transition_duration` | `0.35` | `0.1`–`1.5` seconds |
| `framing` | `"fit"` | `"fit"` or `"fill"` (fills `1080×1920` without bars) |
| `photo_motion` | `true` | Alternating Ken Burns zoom on still images |
| `burn_captions` | `false` | Burns ASS subtitles into video |
| `caption_items` | `[]` | Up to 200 timed captions |
| `title_text` / `title_duration` | `""` / `2.5` | Optional opening title overlay (`0.5`–`10.0`s) |
| `narration_media_id` / `start` / `gain` | `None` / `0` / `1` | Local narration track |
| `source_audio_gain` | `1` | Original clip audio gain (`0`–`2`) |
| `music_media_id` / `music_gain` | `None` / `0.18` | Looped, faded out, ducked under narration |
| `loudness_target_lufs` | `None` | Optional EBU R128 target (`-24` to `-9` LUFS) |

---

## Key Endpoints

### Laptop Dashboard (`http://127.0.0.1:8765`, CSRF + `Origin` required on all `POST` routes)
- `GET /health` — Studio health & active root
- `GET /phone-media` — Unified Phone Media overview & Quick Pair QR
- `POST /phone-media/quick-pair` — Auto-detect Tailscale IP, rotate receiver, return QR code (`no-store`)
- `GET /phone-media/smart-review` — Smart Review & Trash UI
- `GET /phone-media/smart-review/data` — Views: `unwanted`, `keep`, `uncertain`, `stacks`, `marked_unwanted`
- `POST /phone-media/smart-review/embed` — Embed missing previews with local SigLIP 2
- `POST /phone-media/smart-review/batch-review` — Apply `keep` / `protect` / `unwanted` / `later` as one Undo batch
- `POST /phone-media/smart-review/undo` — Revert last review action (LIFO)
- `POST /phone-media/smart-review/queue-trash` — Queue verified unwanted items for phone Trash
- `POST /phone-media/smart-review/clear-trash` — Clear pending Trash queue
- `GET /phone-media/usb-review` — AI Scan Progress & category filters

### Tailscale Paired Receiver (`https://<tailscale-ipv4>:8768`, pinned TLS + Bearer token)
- `POST /pair`, `POST /unpair` — Device pairing / revocation
- `POST /status` — Returns pairing status, laptop AI progress, queued work, and `trash_pending_count`
- `POST /work`, `POST /work/complete` — Pull/complete laptop-queued scan or original requests
- `POST /preview-bundle` — Upload 1-item or batch preview ZIPs (60s timeout)
- `POST /requested-original` — Upload an explicitly requested original (protocol v3)
- `POST /trash-queue`, `POST /trash-confirm` — Fetch queued Trash items (up to 50) and report `RESULT_OK` confirmations

---

## Repository Structure

```text
├── README.md                          # This guide
├── AGENTS.md                          # Assistant workflow rules
├── PHASE-TRACKER.md                   # Build phases & milestones
├── PHONE-MEDIA-STATUS.md              # Phone Media status notes
├── CREATIVE-DIRECTOR-VISION.md        # Long-term creative vision
├── PIPELINE-REMAINING-PLAN.md         # Remaining pipeline roadmap
├── studio/
│   ├── app.py                         # FastAPI Studio worker & Reel renderer
│   ├── project_entry.py               # Assistant-agnostic CLI entry point
│   ├── director_chat.py               # Director chat module
│   ├── handoff.py                     # Handoff ZIP endpoints
│   ├── start-all.ps1                  # One-click Windows launcher
│   ├── check_*.ps1 / check_*.py       # Local verification checks
│   ├── n8n-*.json                     # Sanitized n8n workflow exports
│   └── phone_media/
│       ├── paired_receiver.py         # TLS-pinned Tailscale HTTPS receiver
│       ├── receiver_autostart.py      # Autostart helper for paired receiver
│       ├── remote_work.py             # Scan, original & Trash request queues
│       ├── catalogue.py               # SQLite media catalogue + LIFO Undo history
│       ├── smart_ranker.py            # Local SigLIP 2 ONNX embeddings & ranking
│       ├── smart_review_ui.py         # Smart Review & Marked Unwanted UI
│       ├── dashboard.py               # Unified Phone Media FastAPI router
│       ├── ui_shell.py                # Shared navigation bar & CSS design system
│       ├── usb_review.py              # USB ADB media scanner
│       ├── wireless_review.py         # Tailscale-backed AI review runner
│       ├── apk_delivery.py            # One-time Tailscale APK download server
│       └── ...                        # Bundle, cache, backup, classifications, CLI
└── android/phone-companion/           # Kotlin Android app (v0.7, minSdk 29, targetSdk 35)
    └── app/src/main/java/studio/phonemedia/
        ├── MainActivity.kt            # Live status UI, toggles & Trash prompt
        ├── LiveSyncService.kt         # Foreground 1-by-1 streaming sync + Stop notif
        ├── CameraScanner.kt           # MediaStore queries & typed media URIs
        ├── PreviewBundleWriter.kt     # Resilient preview ZIP builder (skips bad files)
        ├── ScanIndex.kt               # Local 4-part stamp DB (camera-scan.sqlite)
        ├── PairingStore.kt            # AndroidKeyStore AES-GCM token storage & client
        ├── PinnedConnection.kt        # SHA-256 TLS cert pinning
        └── MediaIdentity.kt           # Stable cross-source media identity & revision
```

### Excluded from Git (allowlist `.gitignore`)
The repository uses a strict allowlist (`.gitignore` ignores `*` by default). These stay **strictly local**:
- Personal photos, videos, previews, and rendered exports (`D:\Social Contents\`)
- SQLite databases (`catalogue.sqlite`, `smart-ranker.sqlite`, `usb-review.sqlite`, `devices.sqlite`, `remote-work.sqlite`)
- Pairing certificates, private keys, DPAPI files, and `.env`
- Downloaded SigLIP 2 ONNX model weights (`94.6 MB`)
- Built APKs, Gradle caches, and `.venv313/`
- Test n8n exports (`studio/n8n-test*.json`, backups, imports)

---

## Troubleshooting

- **Phone app shows two icons (a "clone"):** Samsung Dual Messenger (`User 95`) received the APK via plain `adb install`. Remove it with `adb shell pm uninstall --user 95 studio.phonemedia` and always install with `adb install --user 0 -r`.
- **Queued Trash card doesn't appear after re-pairing:** Reinstalling/re-pairing generates a new device ID. Because `paired_receiver.py` filters strictly by device ID, items queued for the old ID won't appear on the new ID until re-linked (after verifying matching `(media_id, revision, size)`).
- **`All requested items must be media items` on Trash prompt:** Fixed in `v0.7` (`CameraScanner.findRequestedPreview()` now returns typed `Images`/`Video` URIs instead of generic `MediaStore.Files` URIs).
- **Gradle fails with `AccessDeniedException` inside OneDrive:** Use `--init-script` to redirect `layout.buildDirectory` to a folder outside OneDrive (e.g. `D:\Social Contents\Phone Media\.Temporary\...`).
- **`/phone-media` returns 404 after restarting Windows:** Make sure `STUDIO_PHONE_MEDIA_ENABLED=1` is set — `studio/start-all.ps1` now sets it automatically.
- **Tailscale `preview-bundle` `TimeoutError`:** On cellular relay (`hkg`, etc.), uploads are slower; `v0.4+` raises the receiver timeout to `60s` and `v0.5+` streams 1 item at a time.
- **`git push` says `Repository not found`:** Verify your active GitHub CLI account with `gh auth status` and switch to the repo owner (`gh auth switch --hostname github.com --user Angad7600123 && gh auth setup-git`).

---

## Security & Safety Principles

- **No silent or permanent phone deletion:** Trash requests always go through Android's `MediaStore.createTrashRequest()` confirmation sheet (30-day Recycle Bin). `protected` items are locked against both `unwanted` and Trash.
- **No unauthenticated remote access:** Tailscale receiver enforces TLS 1.2+ with SHA-256 certificate pinning + Bearer token + device ID scoping. All mutating laptop endpoints enforce `Origin` + CSRF token (`X-Phone-Token`).
- **No auto-posting or external uploads:** Rendering and exporting stop at a verified local `final.mp4` for manual posting. External provider calls require explicit authorization.
- **No secrets in Git:** Strict allowlist `.gitignore` prevents `.env`, keys, certs, DBs, and media from ever being tracked.

---

## Related Documentation

- [AGENTS.md](AGENTS.md) — Assistant-agnostic Reel workflow rules
- [PHASE-TRACKER.md](PHASE-TRACKER.md) — Milestone progress tracker
- [PHONE-MEDIA-STATUS.md](PHONE-MEDIA-STATUS.md) — Phone Media subsystem notes
- [CREATIVE-DIRECTOR-VISION.md](CREATIVE-DIRECTOR-VISION.md) — Collaboration & workspace vision
- [PIPELINE-REMAINING-PLAN.md](PIPELINE-REMAINING-PLAN.md) — Remaining build roadmap
- [studio/README.md](studio/README.md) — Local Studio setup & workflow details
- [studio/IMPLEMENTATION-STATUS.md](studio/IMPLEMENTATION-STATUS.md) — Implementation verification notes
- [VIDEO-PROVIDER-OPTIONS.md](VIDEO-PROVIDER-OPTIONS.md) — Video provider evaluation notes
