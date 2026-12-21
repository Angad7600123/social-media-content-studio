# Social Media Content Studio

A Windows-based n8n studio for planning, editing and producing social-media videos. The working setup combines n8n, a local media worker, Codex or a local model for planning, and a prepared Higgsfield video-generation path.

See [implementation status](studio/IMPLEMENTATION-STATUS.md) for what is implemented and what still needs verification. [Studio setup and usage](studio/README.md) documents the local workflows and their limitations.

The [remaining pipeline plan](PIPELINE-REMAINING-PLAN.md) gives the build order and completion criteria for personal editing, business explainers, and entertainment production.

The repository tracks source, configuration-free workflow exports and documentation. Local media, output videos, model weights, databases, runtime environments, tokens and other account credentials are excluded. It is not a backup of those files. Some check scripts require a locally supplied synthetic speech fixture and model files.


## Keeping history current

Changes in this folder are recorded when they are committed and pushed; Git does
not create commits automatically. Workflows edited in the n8n editor live in
n8n's local database, so export the updated workflow to its corresponding
`studio/n8n-*.json` file, review it for embedded secrets or personal data, and
then commit the reviewed change. The live database and credentials are excluded.

The [creative director vision](CREATIVE-DIRECTOR-VISION.md) records the user’s preferred collaboration model and future project workspace.


Use an AI assistant (Codex, Antigravity, or connected Gemini) in this project for creative direction and pipeline coordination. The n8n chat prototype was unpublished and archived at the user's request; n8n remains the workflow engine. The current priority is a near-final, publishable vertical Reel (mixed photos + videos, voiceover, burned-in captions, and audio polish) with wireless Tailscale Phone Media preferred over USB.
