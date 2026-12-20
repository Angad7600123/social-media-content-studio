# Phone Media development notes

The code is an opt-in local implementation tested with synthetic files. The app and S23 workflows still need real-device verification.

Run from the checkout using the existing Python environment. The Android app lets a user select individual files and save a ZIP containing a metadata manifest and preview JPEGs. Manually copy that preview bundle to the content root. It has not been verified on an S23.

An alternative one-time receiver is available for an explicitly selected preview bundle. Obtain approval before opening a network listener. On a trusted private network, find the laptop's private IPv4 address and run:

```powershell
.\.venv313\Scripts\python.exe -m studio.phone_media.receiver --address <laptop-private-ipv4> --content-root 'D:\Social Contents'
```

Enter the displayed address, certificate fingerprint and one-time code into the phone app, then send selected previews. The receiver uses TLS with certificate pinning and closes after one successful bundle or five minutes. A local synthetic receiver check passed. Actual wireless use, Windows Firewall behavior, app installation and S23 compatibility are unverified. This one-time mode does not establish persistent pairing.

The opt-in Studio Phone Media page can also start a paired receiver. Enter the laptop's private IPv4 address, select Start paired receiver and confirm network exposure. Scan the displayed QR code with the phone's QR scanner and open the app, or enter the address, certificate fingerprint and pairing code manually. Select Pair for automatic previews. The pairing code expires after five minutes. Pairing alone does not enable automatic sending. After reviewing the Android media permission prompt, use Enable automatic Camera previews to opt in. WorkManager attempts batches of up to 50 while charging on unmetered Wi-Fi. Exact timing depends on Android. The phone retains originals. Stop automatic previews and unpair in the app, and revoke the device from the laptop page if needed. The page can optionally enable the receiver when Studio starts. This remains off until explicitly selected.

The phone indexes only permitted items in the primary Camera folder. It compares per-item MediaStore metadata and generation where available, and only advances its processed index after the laptop confirms receipt. Each automatic paired sync reconciles the currently accessible Camera scope. Revoked or removed Camera items are hidden in the catalogue on the next successful automatic sync. If more than 20,000 items are visible, scope reconciliation is incomplete and old items are not automatically hidden. Permission changes while automatic sync is off, or while the phone or receiver is offline, are not reflected until a later successful automatic sync. Revoking the paired device on the laptop hides its catalogue entries immediately. Secure Folder and other albums are not scanned automatically.

For optional access outside the home, connect the Windows laptop and Android phone to the same private Tailscale network. The laptop must remain on and reachable. Enter the laptop's `tailscale ip -4` address when starting a fresh paired receiver, then pair again using the displayed QR code or connection details. The receiver accepts a 100.64.0.0/10 address only when the local Tailscale command reports that exact address for this laptop. TLS certificate pinning and device-token checks remain in force. Only the dedicated receiver is bound to that address; Studio, n8n and Ollama remain on loopback. The existing background worker still requires charging and unmetered Wi-Fi. Android VPN apps can conflict, and the selected tailnet's device access controls and Windows Firewall must allow the connection. This route is implemented but has not been verified on an actual tailnet; do not expose it publicly or use it as evidence of a working remote connection.

For duplicate review, the app can hash up to 50 explicitly selected files after Android media-location permission and confirmation. This reads the selected files on the phone and sends their hashes, not the originals, to the paired laptop. Matching hashes are suggestions for review. Original-byte fidelity and this permission flow are unverified on the S23. Nothing is deleted.

For one selected original, the Studio page displays its device, volume, media ID and revision. Use its Receive this original action or start a fresh receiver with the corresponding four `--original-device`, `--original-volume`, `--original-id` and `--original-revision` arguments. Select the same item in the phone app. It asks before requesting Android media-location access and before sending. If Android cannot associate that selection with the catalogue item or provide original bytes and a verifiable revision, the transfer stops. The receiver checks the authorized identity, revision, byte count and SHA-256 and stores the file in `Phone Media\.Temporary\Transfers`. Original-byte fidelity has not been tested on the S23.

```powershell
.\.venv313\Scripts\python.exe -m studio.phone_media.cli import-bundle 'D:\Social Contents\phone-media-preview.zip'
.\.venv313\Scripts\python.exe -m studio.phone_media.cli search
.\.venv313\Scripts\python.exe -m studio.phone_media.cli report
.\.venv313\Scripts\python.exe -m studio.phone_media.cli clear-expired-previews
```

Capture dates are included when the provider exposes them. Unknown dates are held by the storage report. When Android supplies the relative path, the selected item is marked Camera or Other. Otherwise it is marked Selected and no assumption is made about its backup. All backup status still needs individual verification. Expired cached previews are removed during import or by the manual command. The report never deletes phone media.

To expose the preliminary page, set `STUDIO_PHONE_MEDIA_ENABLED=1` in the environment before starting the local worker and visit `http://127.0.0.1:8765/phone-media`. The page imports preview bundles from the content folder, records review and backup checks, and can request a description from the local model. The existing launcher needs a restart to load changed code. Leave the worker on loopback. Do not enable this on a public network.

The preliminary `stage-original` CLI requires a known SHA-256 and stages a local file. Matching hashes verify the bytes supplied to the staging operation, and do not prove that Android supplied an unmodified original. The isolated workflow below accepts files linked to a verified transfer record.

For selected phone footage, the optional isolated worker uses a separate database and allows local editing routes only. It does not expose cloud generation, external planning or entertainment routes. Start it in a separate terminal with `.\studio\phone_media\start-private.ps1`. It uses the configured content root and binds to loopback on port 8767.

After a verified original transfer, `.\.venv313\Scripts\python.exe -m studio.phone_media.private_entry prepare <device> <volume> <media-id> <revision>` stores a selected photo or prepares a selected video using `studio.project_entry` and verifies its managed hash. The Studio page also offers these actions. It initially retains the staging file because several catalogue items may refer to the same bytes. To release that temporary copy after all references are linked, use `private_entry cleanup-staged` with the same four identifiers, or its Studio button. It verifies every linked managed copy before removing the staging file.

Set `$env:STUDIO_PHONE_MEDIA_PRIVATE='1'` in the command window and use `python -m studio.project_entry` from the project virtual environment for `create`, `edit`, `status`, `revise` and `approve`. The existing n8n project-edit webhook forwards opaque project and media IDs plus edit timing to the isolated worker. Private edit notes are rejected on this path. Follow the project's exact-preview approval rule before export. The private studio and forwarding path must be running for this to work.

The Phone Media page can start the private editor, create a Personal or Business project from your brief, and arrange explicitly selected video ranges in a timeline. Enter an earlier job ID to create a revision. It shows links for job status and preview. After reviewing the exact preview, its fingerprint can be explicitly approved for export and the resulting file can be checked against that fingerprint. A synthetic multi-range preview and revision were verified. The new dashboard approval flow has not been tested with an actual export. The page does not publish.

`python -m studio.phone_media.private_entry transcribe <device> <volume> <media-id> <revision>` runs the existing local Whisper transcription on a prepared video and makes the transcript searchable in the catalogue. It has not been verified on actual phone footage.

The page can request a local scene-detection pass or local transcription for a prepared video, and up to three local Qwen frame descriptions. Sampled frames do not cover all video. Check playback before using suggested scene boundaries. A synthetic local vision attempt was blocked by the 2 GiB free-RAM safeguard. The local models have not been assessed against real S23 footage or personal preferences.

`python -m studio.phone_media.maintenance --watch` optionally runs local preview-cache cleanup daily and creates one storage report per week until stopped. It does not upload or delete phone media. No Windows scheduled task is installed automatically.

Use `python -m studio.phone_media.cli backup-metadata` to create a local ZIP under `Phone Media\Metadata\Backups`. Use `python -m studio.phone_media.cli verify-backup <zip-path>` to check its checksums. `python -m studio.phone_media.cli recover-copy <zip-path>` extracts a verified copy into a new recovery folder without replacing live data. Each database is snapshotted separately, so the archive is not a single cross-database transaction. It contains private metadata and pairing files, but excludes original media and project files. Windows DPAPI-protected pairing material needs the same Windows account. Verification checks archive integrity and does not prove a complete or restorable backup.
