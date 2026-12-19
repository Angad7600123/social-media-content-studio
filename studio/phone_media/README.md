# Phone Media development notes

The code is an incomplete, opt-in local prototype. It does not transfer phone originals or provide authenticated wireless access.

Run from the checkout using the existing Python environment. The Android app lets a user select individual files and save a ZIP containing a metadata manifest and preview JPEGs. Manually copy that preview bundle to the content root. It has not been verified on an S23.

```powershell
.\.venv313\Scripts\python.exe -m studio.phone_media.cli import-bundle 'D:\Social Contents\phone-media-preview.zip'
.\.venv313\Scripts\python.exe -m studio.phone_media.cli search
.\.venv313\Scripts\python.exe -m studio.phone_media.cli report
.\.venv313\Scripts\python.exe -m studio.phone_media.cli clear-expired-previews
```

The bundle stores unknown capture dates. Such items are held by the storage report. Selecting files with the system picker does not identify their original folder, so items are marked Selected and no assumption is made about Google Photos backup. Cache cleanup is manual. The report never deletes phone media.

To expose the preliminary read-only page, set `STUDIO_PHONE_MEDIA_ENABLED=1` in the environment before starting the local worker and visit `http://127.0.0.1:8765/phone-media`. The existing launcher needs a restart to load changed code. Leave the worker on loopback. Do not enable this on a public network.

The preliminary `stage-original` CLI requires a known SHA-256 and stages a local file. Matching hashes verify the bytes supplied to the staging operation, and do not prove that Android supplied an unmodified original. It is not connected to the existing video importer or project workflow.
