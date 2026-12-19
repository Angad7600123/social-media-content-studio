# Studio implementation status

## Latest update, 19 December 2026

A user-approved Google Flow test produced a five-second vertical video showing a person walking while lightning appears in the distance. It was downloaded and imported manually and has a visible Google watermark. The existing n8n assembly form produced local job `68072fb9-1584-470d-b477-2376ef0a9e83`, with a preview awaiting review at `C:\Users\singh\Documents\n8n\studio-data\projects\68072fb9-1584-470d-b477-2376ef0a9e83\preview.mp4`. This proves a single real imported clip can reach preview; automated Google generation, combining multiple sources, final approval and export remain unverified. Later sections are historical where they differ from this update.

Flow credits are separate from the Google Gemini Developer API. Google AI Studio requires the user to review its eligibility declaration and terms before creating a free API key; API billing and model access have not been verified. No paid API run has been authorized. See `VIDEO-PROVIDER-OPTIONS.md` and `PHASE-TRACKER.md` for current provider details and remaining work.

Updated 17 December 2026.

## Working and tested

- n8n 2.48.7 runs on localhost using the relocated database. The owner account
  has been set up. The old OpenAI Next mapping was removed from the launchers.
- n8n intake, review/1080p export, and revision forms are published locally.
  An end-to-end synthetic test covered n8n intake, local processing, a revision,
  approval, and final export. The published instance was also tested with a
  synthetic clip, including a two-clip fade job.
- n8n also has published workflows for individual clip analysis, local creative
  planning, and rendering an approved plan. The existing end-to-end synthetic
  test passed through these, a natural-language plan revision, and a preview
  review using the local Qwen3-VL 4B instruction model.
  Planning is asynchronous, describes one sample frame per clip, and checks
  model-proposed clip IDs and time ranges before a plan can be rendered.
  Cloud access is disabled on the local model server. Optional local reference
  media provide sampled-frame style guidance; source and reference IDs persist
  across plan revisions.
- Interrupted local jobs are re-queued on worker startup. Render attempts use
  separate staging folders and atomically replace the finished output.
- The media worker copies local inbox files into a local catalogue, checks
  SHA-256, extracts sample frames, detects scenes, transcribes with a local
  Whisper tiny model, and creates SRT, an OTIO cut list, and an MP4 preview.
  It runs on localhost and uses the Documents/n8n/studio-data directory.
- Editing currently chooses input order and a short section near the first
  transcribed speech. A revision is a new job with explicit clip time ranges.
  Cut and fade-to-black transitions are available. Approval renders a 1080x1920
  MP4. The OTIO file contains cuts, and the fade and SRT are separate.

## Still to implement or verify

- Real footage, a creative brief and reference videos have not been provided.
  The 30–45 second personal Reel and the quality of the edit have not been
  tested on real footage.
- The local model proposes a rough cut from one sampled frame and up to twelve
  transcript segments per clip. Plan revisions use natural-language notes.
  Preview review analyses one or three sampled frames and caption text; it does
  not listen to the audio or inspect every frame. References are limited to one
  visual sample each; full reference comparison, persistent style learning, and
  detailed video understanding remain unimplemented. Whisper tiny
  should be checked for transcription quality before relying on its captions.
- Codex is now a selectable planning controller, alongside local Ollama. A
  synthetic Codex planning and revision run passed through n8n. A Claude Code
  controller has been prepared but Claude is not signed in and the path has not
  been verified. Automatic editor switching is not implemented.
- Story-series state, proposed episode endings, conflict detection, and explicit
  continuity approval are implemented and tested. Codex can turn an episode
  brief into a structured storyboard and individual visual prompts; a selected
  shot can become a Higgsfield draft. They do not yet create an animated episode. Higgsfield CLI is installed; the per-shot text-to-video
  quote and approval route is implemented, but account login, real quote format,
  model selection, live generation and downloading remain unverified. A local
  storyboard assembly route was tested with synthetic clips and a supplied
  voiceover; generated Higgsfield shots have not been used with it.
  The user chose to reconnect Higgsfield later and has not selected the first
  video idea. Publishing has been deferred.
- The OTIO output has not been verified in the chosen target editor. The
  previous assistant installed Lumen while investigating the editor; the user
  clarified that the task is to set up the n8n pipeline. Lumen is not part of
  the current automatic workflow.
- Business source and claim records with human review are available, but the
  full explainer workflow and graphics are not complete. Private phone backup,
  the complete entertainment production flow, scheduler, and publishing are not set up. The source plan makes these later
  phases and calls for separate decisions about backup and paid generation.

## Running

Start both local services with
`C:\Users\singh\Documents\n8n\start-studio.ps1`. Open the n8n editor at
`http://127.0.0.1:5678` and the local job list at
`http://127.0.0.1:8765/`. Put clips in
`C:\Users\singh\Documents\n8n\studio-data\inbox`.


## Prepared after the last checks

At the user's request, the following additions were built without simulated
provider tests; validate them gradually after accounts and real inputs are ready:

- Automatic Higgsfield status polling and download to the media catalogue,
  explicit selection of generated shot IDs for assembly, and reconciliation of
  an uncertain provider submission. Actual provider responses, delivery hosts,
  credits, credentials and restart recovery remain unverified.
- Optional Windows synthetic narration from storyboard text. A supplied
  narration file and synthetic shot assembly were checked earlier, but the new
  speech generation path has not been exercised end to end.
- A ZIP-based OTIO handoff with referenced media and sidecars. Relative media
  paths and import in any external editor still need verification.
- A business explainer planning form using a reviewed source record. Graphics,
  complete factual review of the generated edit and a real pilot remain open.


## Connection update, 18 December 2026

- Higgsfield CLI authentication succeeded and its sole listed workspace was
  selected. The workspace showed 10 credits at that time. No generation was
  submitted. The user chose Seedance 2.0 Mini as the first model; 9:16 is now
  the default for new shot requests. Current credit prices can change.
- The user does not have a Claude subscription, so Claude remains unconnected.
  Codex is signed in. No Claude purchase or API billing was enabled.
- The user created a private Notion integration, shared the Social Media page,
  and saved the credential directly in n8n. A manual read-only execution saved
  a local snapshot of 183 top-level blocks. Nested blocks and child pages are
  not included; automatic idea ingestion is not yet implemented.


## Historical creative co-director chat prototype

On 19 December 2026, at the user's request, the workflow was unpublished and archived. Creative control is through the Codex app in this project. See `PHASE-TRACKER.md` for current phase status. The details below describe the retired prototype.

The user chose the quickest n8n chat to test the core interaction before a
standalone project workspace. The n8n hosted chat and a local Codex chat bridge
were prepared. The user confirmed that it replied to a real message, though
the reply took some time. Codex is configured to use GPT-6.2-Sol; the exact
model used for that individual reply was not independently logged. The chat currently discusses and drafts only; it
does not execute studio actions, use Notion, generate media or spend credits.
Messages are kept by session in the local database, with a 12-exchange context
window; named projects, specialist chats and restored chat history remain
future work. See `CREATIVE-DIRECTOR-VISION.md` for the user's full direction.

Changes prepared in the workspace but not yet applied to the running worker:
an opt-in `/notion` prefix to include text from the latest saved, potentially
stale and truncated top-level Notion snapshot, and timing of future Codex
calls. The snapshot excludes nested blocks and child pages. These additions
need a worker restart and a real-use check before they can be described as live.
