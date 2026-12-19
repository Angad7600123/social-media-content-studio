# Phone Media development notes

The code is an incomplete, opt-in local prototype. It does not transfer phone originals or provide unattended synchronization.

Run from the checkout using the existing Python environment. The Android app lets a user select individual files and save a ZIP containing a metadata manifest and preview JPEGs. Manually copy that preview bundle to the content root. It has not been verified on an S23.

An alternative one-time receiver is available for an explicitly selected preview bundle. Obtain approval before opening a network listener. On a trusted private network, find the laptop's private IPv4 address and run:

```powershell
.\.venv313\Scripts\python.exe -m studio.phone_media.receiver --address <laptop-private-ipv4> --content-root 'D:\Social Contents'
```

Enter the displayed address, certificate fingerprint and one-time code into the phone app, then send selected previews. The receiver uses TLS with certificate pinning and closes after one successful bundle or five minutes. A local synthetic receiver check passed. Actual wireless use, Windows Firewall behavior, app installation and S23 compatibility are unverified. Pairing is temporary for each session; persistent pairing and background sync are not yet implemented.

For one selected original, the Studio page displays its device, volume, media ID and revision. Start a fresh receiver with the corresponding four `--original-device`, `--original-volume`, `--original-id` and `--original-revision` arguments. The app must still have that same selection and its revision in memory from preparing previews. It asks before requesting Android media-location access and before sending. If the provider cannot supply original bytes or a verifiable revision, the transfer stops. The receiver checks the authorized identity, revision, byte count and SHA-256 and stores the file in `Phone Media\.Temporary\Transfers`. It is not yet registered with Studio, and original-byte fidelity has not been tested on the S23.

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

After a verified original transfer, `.\.venv313\Scripts\python.exe -m studio.phone_media.private_entry prepare <device> <volume> <media-id> <revision>` prepares the selected video using `studio.project_entry` and checks the managed copy's hash. It initially retains the staging file because several catalogue items may refer to the same bytes. To release that temporary copy after all references are linked, use `private_entry cleanup-staged` with the same four identifiers. It verifies every linked managed copy before removing the staging file.

Set `$env:STUDIO_PHONE_MEDIA_PRIVATE='1'` in the command window and use `python -m studio.project_entry` from the project virtual environment for `create`, `edit`, `status`, `revise` and `approve`. The existing n8n project-edit webhook forwards opaque project and media IDs plus edit timing to the isolated worker. Private edit notes are rejected on this path. Follow the project's exact-preview approval rule before export. The private studio and forwarding path must be running for this to work.
