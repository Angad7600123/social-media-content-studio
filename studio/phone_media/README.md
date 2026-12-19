# Phone Media development notes

The code is an incomplete, opt-in local prototype. It does not transfer phone originals or provide unattended synchronization.

Run from the checkout using the existing Python environment. The Android app lets a user select individual files and save a ZIP containing a metadata manifest and preview JPEGs. Manually copy that preview bundle to the content root. It has not been verified on an S23.

An alternative one-time receiver is available for an explicitly selected preview bundle. Obtain approval before opening a network listener. On a trusted private network, find the laptop's private IPv4 address and run:

```powershell
.\.venv313\Scripts\python.exe -m studio.phone_media.receiver --address <laptop-private-ipv4> --content-root 'D:\Social Contents'
```

Enter the displayed address, certificate fingerprint and one-time code into the phone app, then send selected previews. The receiver uses TLS with certificate pinning and closes after one successful bundle or five minutes. A local synthetic receiver check passed. Actual wireless use, Windows Firewall behavior, app installation and S23 compatibility are unverified. Pairing is temporary for each session; persistent pairing and background sync are not yet implemented.

```powershell
.\.venv313\Scripts\python.exe -m studio.phone_media.cli import-bundle 'D:\Social Contents\phone-media-preview.zip'
.\.venv313\Scripts\python.exe -m studio.phone_media.cli search
.\.venv313\Scripts\python.exe -m studio.phone_media.cli report
.\.venv313\Scripts\python.exe -m studio.phone_media.cli clear-expired-previews
```

Capture dates are included when the provider exposes them. Unknown dates are held by the storage report. When Android supplies the relative path, the selected item is marked Camera or Other. Otherwise it is marked Selected and no assumption is made about its backup. All backup status still needs individual verification. Expired cached previews are removed during import or by the manual command. The report never deletes phone media.

To expose the preliminary page, set `STUDIO_PHONE_MEDIA_ENABLED=1` in the environment before starting the local worker and visit `http://127.0.0.1:8765/phone-media`. The page imports preview bundles from the content folder, records review and backup checks, and can request a description from the local model. The existing launcher needs a restart to load changed code. Leave the worker on loopback. Do not enable this on a public network.

The preliminary `stage-original` CLI requires a known SHA-256 and stages a local file. Matching hashes verify the bytes supplied to the staging operation, and do not prove that Android supplied an unmodified original. It is not connected to the existing video importer or project workflow.
