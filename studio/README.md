# Local media worker

Creative projects use `POST /projects`, `GET /projects/{id}` and
`PUT /projects/{id}` to retain the brief, references, decisions, tasks and next
action. The update needs the current `expected_version`, so a stale conversation
does not overwrite newer decisions. `POST /projects/{id}/edits` accepts the same
clip list, transition and optional voiceover as the shared edit endpoint. It
links the job and its revisions to the project. It requires analysed media and
does not itself choose clips or request generation. Open `/docs` for the inputs.

The Codex-facing command `python -m studio.project_entry` provides `create`,
`list`, `show` and `edit` actions. The edit action reads a local JSON edit
request and sends it through the `Content Studio - Start Project Edit` n8n
workflow. The workflow export is `studio/n8n-project-edit.json`. It needs to
be imported and published before this action is usable. Project records use the
local worker directly. The project workflow only submits the selected shared
edit and does not generate shots, approve a preview, or publish content.

This is an early implementation of the media catalogue and offline preview renderer.
Run `./studio/start.ps1` from PowerShell. The API is on
`http://127.0.0.1:8765` and its documentation is at `/docs`.

The studio uses the isolated Python 3.13 environment in `.venv313`. The renderer
uses the FFmpeg binary supplied by imageio-ffmpeg. Run
`./.venv313/Scripts/python.exe -m studio.check_local` for the offline
synthetic-clip check.

Place footage in `C:\Users\singh\Documents\n8n\studio-data\inbox`. The `POST /ingest` endpoint accepts a
filename relative to that inbox. It makes a separate local copy in the media
catalogue and uses SHA-256 to recognize duplicate files. `GET /media` lists IDs.
`POST /jobs` accepts a request ID and a list of clip IDs with start and end times
in seconds. `GET /jobs/{id}` reports the preview path or error.

The n8n workflows are published on localhost. Start a preview from
`http://127.0.0.1:5678/form/cb938f06-352d-4fa0-8e10-59cf3611c001`.
Review jobs at `http://127.0.0.1:8765/`. Approve a preview through
`http://127.0.0.1:5678/form/9e6f3b12-07d4-4a17-889a-bd27976645e2`;
the approval workflow renders a 1080x1920 final MP4. A revision workflow is at
`http://127.0.0.1:5678/form/c0c7bfb8-653d-46e1-ad99-1cf780f3a361`.
For a model-proposed cut, first analyse each local clip through
`http://127.0.0.1:5678/form/357f4eba-ec57-476f-b241-188b514f808a`.
Analyse any reference clips the same way. The job list shows media IDs. Enter source IDs, an optional list of reference IDs, and a goal at
`http://127.0.0.1:5678/form/a8b9c3d0-43b9-4bda-86bb-b27038a287d3`.
Review the saved plan at the local job list, then enter its plan ID at
`http://127.0.0.1:5678/form/479583f1-7954-44c5-a783-ddde0366d29a`
to render a preview. The shared render-plan workflow accepts an optional
registered voiceover media ID for personal and business plans. Story assembly
uses the same mixer. A revision keeps the existing voiceover unless it supplies
a replacement or uses `clear_voiceover=true`. The export includes the mix and
the editor ZIP includes the original voiceover as a separate asset.
To revise a plan, use
`http://127.0.0.1:5678/form/8588f0e8-a9d2-4ea1-a64a-87b529c8aeb4`.
To request a model review of sampled frames and captions, use
`http://127.0.0.1:5678/form/6b8b30e5-d5a1-4c31-bd94-e95ec88f8193`.

The local dashboard at `/` also starts jobs and lists previews. The service analyses
clips, detects scenes, transcribes locally using Whisper tiny, and creates
`timeline.otio`, `captions.srt`, and a 720x1280 preview.
The automatic draft uses input order and chooses a short opening around the first
transcribed speech segment where one is available.
It supports cuts or fade-to-black transitions. The OTIO timeline represents
cuts; fades and captions are separate. The model can make transcription mistakes.

The published forms were tested with synthetic footage. Local AI story selection
uses one sampled frame and up to twelve transcript segments per clip. Preview
reviews use one or three sampled frames and captions; they do not inspect all
frames or listen to the audio. Reference guidance describes one sampled frame per reference; it does not learn a persistent style or compare complete videos. Direct cut-list revisions require JSON with media IDs and
precise start and end times; creative plans also accept revision notes.
The automatic cut uses source order and a simple speech-based rule, so a real
creative review is still needed. The worker re-queues interrupted local jobs
at startup.


## Creative controller and story continuity

The planning form lets you select `codex`, `claude` or `local`. Codex uses the signed-in
Codex CLI and sends the goal, up to twelve transcript segments per source, and
one sample frame per source and reference to the online Codex service. The local
option uses Ollama. Claude uses Claude Code and receives the brief, transcript excerpts and local frame descriptions; it requires a separate Claude sign-in. All produce a checked cut list; none can understand a
whole clip from a single sample. The choice is retained on revision. Actual
creative quality still needs to be assessed with real footage.

Story forms keep a series, world bible, and state locally. Create a series at
`http://127.0.0.1:5678/form/e19c0293-080f-4568-b0a0-1da27670efc7`, draft an
episode at `http://127.0.0.1:5678/form/5156c765-e5ea-4c1a-b576-2ee638ee6208`,
turn a draft into a Codex storyboard at
`http://127.0.0.1:5678/form/571b0b6a-ddcd-4d7a-842d-e093602b5664`,
and review and approve its ending at
`http://127.0.0.1:5678/form/9d581ec9-bcda-489a-8397-4475f441ffe1`. State is a
JSON object, for example `{"location":"forest","health":100,"inventory":[]}`;
it is supplied by you, not generated by the system. Codex produces a shot list
with visual prompts, but it does not automatically render, submit, or approve
shots. A stale draft cannot
replace a state advanced by another approved episode.

## Business and learning

The local source-review forms store user-provided sources, claims and a human
review. Factual claims need a listed source before the record can be approved;
the system does not independently verify whether that source supports the claim.
Use `http://127.0.0.1:5678/form/656464bd-c469-4473-81bb-cbd603959f2f`
to create a record and
`http://127.0.0.1:5678/form/821b9d89-2912-4ef8-be7f-cdd8cef87db9`
to record a review. This is a research record, not yet an automated fact-checker
or a complete business-video production pipeline.

## Higgsfield shot preparation

Higgsfield's official CLI uses the signed-in Higgsfield account and its credit
balance; the separate developer API is not used here. The initial route is
text-to-video only. You can prepare an individual storyboard shot at
`http://127.0.0.1:5678/form/9536736f-a61c-440f-9b36-42f31125a03e`,
or create a shot directly. Choose a model ID from your account's model list; request and inspect a quote; then explicitly approve that exact shot and
quote before submitting. Draft: `http://127.0.0.1:5678/form/f699ce53-ffc8-4f38-9810-28a7691257fc`;
quote: `http://127.0.0.1:5678/form/679fdc5b-ae6f-4c14-af33-e6c619b7169d`;
submit: `http://127.0.0.1:5678/form/71f6bad2-afce-48a9-8593-050a4234b630`;
status: `http://127.0.0.1:5678/form/85cb3d6b-b97a-451c-be43-f7b7f25180da`.
The saved shot and quote ID are shown on the dashboard. After submission, n8n is configured to poll the provider and import a completed result into the media library; this path is not yet verified with a real account. A changed provider quote
must be reviewed again. An ambiguous submission stops for manual reconciliation;
never simply resubmit without checking the account's generation history. Live account access, actual quote format, generation, downloading, and automated assembly have not yet been verified.


## Assemble a storyboard preview

Put the finished shot clips in the inbox and analyse each using the video
analysis form. Give the [storyboard assembly form](http://127.0.0.1:5678/form/ad344a9c-8eae-451a-8546-192cf2cfdb50)
one media ID for each shot, in order. Clips shorter than their planned shots
are rejected. Longer clips start at their beginning and are trimmed to the
planned shot duration. The result enters the existing preview/revision/approval
flow. The job links to its storyboard and to `planned-narration.srt`, which
contains the planned words over their shot intervals; it is not a transcript.

For an optional supplied voiceover, put the audio file in the same inbox, use
[register narration](http://127.0.0.1:5678/form/802f366d-fb80-490b-973c-958aa28cab70),
and enter its media ID in the assembly form. It starts at the beginning and is
mixed with the original clip audio in previews and final exports. Audio longer
than the video is rejected. The OTIO timeline does not include the mixed-in
voiceover; keep the original narration file for editing. Synthetic Windows voice generation is available separately; it and precise word-level caption alignment have not been verified.

Higgsfield prompts are saved with line breaks converted to spaces for review
before quoting, because of an unresolved CLI report of truncating prompts at
blank lines. Real account behavior remains unverified.


## Additional prepared handoffs

- A selected set of completed storyboard generation-shot IDs can be assembled
  using `http://127.0.0.1:5678/form/2c12f247-7a4f-4f37-b06a-ec7023190377`.
  The selected IDs must match the storyboard positions; there is no automatic
  choice between alternative takes.
- Local narration can be generated from storyboard text with an installed
  Windows voice at `http://127.0.0.1:5678/form/a691b71d-bdb5-4557-a294-e38afd7621a8`.
  Available voices are listed at `http://127.0.0.1:8765/story/voices`.
  Listen to the resulting WAV before using it. This path is not yet verified
  end to end, and narration can be longer than the planned video.
- For a portable handoff, `http://127.0.0.1:5678/form/ac504dd3-7301-408c-93b0-04453b21e04d`
  prepares a ZIP with the OTIO timeline, source media, caption sidecars, and
  preview/final MP4. It can consume significant disk space. Its editor import
  compatibility and relative media references are not yet verified.
- A reviewed business source record can be used to create an edit plan via
  `http://127.0.0.1:5678/form/2b115ba3-e3c2-4c25-b807-aad8c26c493c`.
  The record is linked to the planning job; the system does not independently
  check whether the plan accurately represents the sources.
- If a generation submission is uncertain, inspect the Higgsfield account
  history and use `http://127.0.0.1:5678/form/6feb076e-9947-4b9f-8c2c-c9cd0685a6e5`
  to link an identified job. Checking or reconciling does not submit a new job.

- To prepare multiple storyboard shots, use
  `http://127.0.0.1:5678/form/27d02deb-6e4d-408a-bc15-0f2294fd6dca` and
  provide one model ID per shot in order. The drafts do not use credits.
  Request estimates for several drafts with
  `http://127.0.0.1:5678/form/e13c9d5a-caca-4a0d-8067-b8623da2c1c7`.
  Approve each exact shot and quote separately before generation.


## Notion connection (draft)

The draft workflow `Content Studio - Read Social Media Notion Plan` reads the
first-level blocks of the user's Social Media page into a local snapshot when
run manually. The Notion node needs a private n8n credential and the Notion
page must be shared with that integration. It does not read child pages or
nested blocks, run on a schedule, or update Notion. The user connected the
credential and a manual read succeeded on 18 December 2026. Open the workflow at
`http://127.0.0.1:5678/workflow/HnotionRead00001`.

Higgsfield CLI access is authenticated. The first selected model is
`seedance_2_0_mini`; the shot forms default to a 9:16 aspect ratio. Estimates
are configuration-specific and the workflow still requires explicit approval
before generation.


## Creative control in Codex

Use the Codex app in this project for creative control. The n8n chat workflow was unpublished and archived on 19 December 2026. Existing conversations remain stored; n8n continues to coordinate production workflows.

Real footage, paid generation and several phase acceptance criteria still need real-world validation.

For a storyboard, `GET /story/storyboards/{storyboard_id}/production` reports shot candidates, provider and quote IDs, imported media, narration and assembly status together. It makes no selections or provider calls. Real storyboard use remains to be verified.

Business graphics: after a human approves a source dossier, `POST /business/dossiers/{id}/graphics` can create a vertical claim card or takeaway card as an analysed media clip. Each request records the dossier, chosen claim and resulting media ID; factual review is still the user's responsibility. `GET` on the same path lists results. The clip can be explicitly selected for an edit. The initial design is a static text card, not an auto-generated chart or animated diagram.

The existing business review workflow also offers [Create a business graphic](http://127.0.0.1:5678/form/8d6728c1-adf3-481e-8769-385a1d60680f); the source-review form remains available. The form was published and is reachable, but has not yet been exercised with a real approved source dossier.

Mixed story sources: `POST /story/assemblies/from-selections` accepts ordered `shots`, each containing exactly one `media_id` (local or externally rendered video) or `generation_shot_id` (a downloaded provider shot associated with that storyboard position). It checks clip availability and duration, records generation provenance, and sends the assembly to the existing review/export flow. Narration is optional. It does not select content, trigger generation, or approve an export.

The existing [story assembly form](http://127.0.0.1:5678/form/2c12f247-7a4f-4f37-b06a-ec7023190377) was updated to accept one `media:<media ID>` or `generation:<shot ID>` per line; unprefixed IDs continue to mean generation shots. The form is reachable, but mixed-source assembly is not yet verified with real assets.
