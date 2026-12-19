# Phone Media status

Branch: codex/phone-media-studio

- Separate SQLite catalogue supports selected metadata, folder filtering, revision-aware invalidation, protection, tags, review notes, evidence and an age report. The opt-in Studio page imports manually selected preview bundles, records review and evidence, and offers local single-frame descriptions.
- Foreground Android app selects individual items and writes a preview bundle, using stable installation-specific item IDs and capture dates where the picker exposes them. The local CLI or Studio page imports that bundle. A debug APK rebuilt successfully with Gradle and the local SDK at `android/phone-companion/app/build/outputs/apk/debug/app-debug.apk`. Installation and actual S23 access have not been performed.
- Local staging verifies a caller-supplied SHA-256. It does not establish that Android supplied original bytes and is not integrated with managed media.
- A disabled-by-default one-time TLS receiver and Android sender can transfer selected preview bundles. A synthetic localhost check verified the certificate fingerprint, rejection of an incorrect code and a successful import. Real S23, trusted Wi-Fi and firewall behavior remain unverified. Persistent pairing and automatic transfer are not implemented.
- Check A passed: `.venv313\Scripts\python.exe -B -m studio.phone_media.check_a`.
- Check B passed for local staging only: `.venv313\Scripts\python.exe -B -m studio.phone_media.check_b`. The plan's managed-import portion remains unverified. Check C remains pending.
- A local Qwen description command is implemented for cached previews, but has not been run. Visual similarity comparison is available through the CLI and does not establish exact duplicates. A technical suggestions page ranks up to three sampled frames by exposure and edge detail. It has not been calibrated to creative preferences. Missing: persistent pairing, incremental scanning, WorkManager, full review interface and timeline, personal preference ranking, phone original requests, managed transfer integration, n8n preview, scheduled cache cleanup and full privacy enforcement in existing Studio routes. The report must not be used for removal decisions.
- No real phone access, transfers, uploads or provider calls performed.
