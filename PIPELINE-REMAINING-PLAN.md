# Content Studio — remaining implementation plan

This plan consolidates the [original implementation plan](n8n%20Social%20Media%20Automation%20Plan.md), the [creative director vision](CREATIVE-DIRECTOR-VISION.md), and the [phase tracker](PHASE-TRACKER.md). It follows the latest decisions about controlling production from Codex, keeping the studio simple to operate, and moving the whole pipeline forward while video providers are deferred. The saved Notion snapshot covers top-level blocks. Use the three account briefs in the original plan as the current baseline and review relevant child pages before using them as creative requirements.

## How the studio should work

```mermaid
flowchart LR
    A[Codex in the studio project] --> B[One project brief]
    B -->|Footage and other existing assets| G[Shared editing and finishing in n8n]
    B -->|Entertainment needs new shots| F[AI shot generation and ingest]
    F --> G
    G --> H[Preview and review]
    H -->|Request changes| B
    H -->|Approve this version| I[Export and editor handoff]
```

You lead as manager, director, and writer. In a Codex conversation for a creative project, the co-director can offer ideas when you have none, ask focused questions, challenge a weak beat or edit, suggest alternatives, and revise the proposal with you. An approved brief moves into n8n. The same project retains its brief, selected media, decisions, tasks, versions, and next action so work can resume across conversations. A main conversation and optional writer, editor, researcher, or visual specialist conversations can share that saved project context as the workflow matures.

Use one production entry point from Codex. Personal, business, and entertainment are project profiles. Personal and business start with footage and other existing assets. Business can attach a source dossier and use source review and graphics as optional preparation and review tasks. Entertainment can attach a storyboard, maintain series continuity, and generate missing shots upstream. Approved generated shots join the same media catalogue as footage and graphics. Every profile uses the same cut, voiceover, captions, audio mix, transitions, visual effects, preview, revision, approval, and export capabilities. Group or archive superseded n8n entry points after validating their replacement. Codex is the creative interface and the standalone n8n chat is archived.

## Starting point

| Area | What already exists | What still needs proving |
| --- | --- | --- |
| Shared foundation | Local n8n and media worker, media catalogue, analysis, preview, revision, export, and a private GitHub repo for source and workflow exports | Reliable recovery and a project record that links the steps in each production path |
| Personal editing | Footage ingest, scene and transcript analysis, cut planning, captions, audio, preview and export components | A real Reel from your footage and an editable timeline in your chosen editor |
| Business | Source dossier, human claim review, explainer planning, and reviewed text cards | Charts and diagrams from supplied evidence, a full explainer, and traceability through the edit |
| Entertainment | Series and continuity state, storyboard, narration and shot assembly components. A real five-second clip imported manually reached preview | A complete episode with several shots, sound, readable graphics and reviewed continuity |
| Notion and providers | Read-only top-level Notion snapshot, Higgsfield shot tracking, and a manual Flow import path | Selective Notion intake and a confirmed paid generation route if needed later |

## Build order

### 1. Make one production path visible from Codex

- Add a saved project record for each creative work item. Keep the account, brief, references, decisions, active revision, tasks, media IDs, job IDs, and current review state together. Separate your preferences from project decisions so each creative can take a different direction.
- Map one production entry point to one shared edit job. Use profile and asset provenance to determine which preparation tasks apply. Generate shots only when the project explicitly requests them. Show the current action, blocking input, preview, or error in the existing dashboard. Keep specialist forms available while existing projects migrate.
- Document startup and recovery around `localhost:5678`. Keep the n8n database and its encryption configuration together in a local backup. Keep private footage, credentials, and working data outside GitHub. Use the existing password saved in Google Password Manager for this host and port if prompted.
- Done when a project can be resumed from a fresh Codex conversation using its saved state, and an interrupted local job has a clear recovery path without creating a duplicate.

### 2. Finish shared review, export, and editor handoff

- Use one edit specification with media IDs, clip ranges, narration or recorded voiceover, captions, transitions, graphics and effects. Keep these available across profiles and store the settings with the revision that uses them. Add an effect once in the shared edit flow so every project can use it.
- Tie feedback, approval, and export to the exact preview revision shown to you. A changed cut, caption, transition, or mix produces a new version while the earlier preview and decision remain available. Reuse the current renderer and media catalogue.
- Store the original source references, edit decisions, captions, audio, and review notes with the project. Export the approved vertical MP4 and a portable edit package with the timeline and any elements that need to be applied separately or are baked into the video.
- Test the handoff by opening a real project in the editor you choose and changing a cut. Keep FFmpeg as the current renderer and document the boundary between rendering, external timeline editing, and scene or motion work. DaVinci Resolve is a candidate for editing, and Blender is a candidate for scene renders. Each needs validation for its role. Lumen remains outside the current implementation scope.
- Done when you can request one targeted revision, review the updated preview, approve that version, and open its edit package in the chosen editor.

### 3. Produce a personal Reel from your footage

- Use 10–20 original clips and up to three style references as the initial pilot target. Catalogue the footage, review the transcript and useful scenes, and agree on a hook, pacing, and story before editing. Preserve dialogue, ambience, and personality, with captions and sound checked in review.
- Route the job through edit-only production. Codex can use creative context and available footage context as authorized for planning. The edit job sends no media to any video generation provider unless you explicitly request a separate generated shot or effect.
- Done when a 30–45 second vertical Reel reaches approval with an MP4, captions, review notes, and the editor handoff from step 2. Build the reusable path while your footage is pending.

### 4. Produce a sourced business explainer

- Connect the approved source dossier to the script and production timeline. Tie each checkable claim and each figure in a graphic to its source and keep personal experience and opinion clearly labelled. Review the claims before production and verify their presentation in the preview.
- Extend the existing text cards with a simple chart or diagram based on supplied values or relationships. Record its inputs and source references. Assemble the graphics with footage or narration through the same preview, revision, and export path as the personal Reel.
- Done when a 30–60 second explainer has two readable graphics, a clear takeaway, and a source list that lets you trace its factual claims. Carousel templates can follow once the explainer path is usable.

### 5. Produce a complete entertainment episode

- Use a series record to keep the world, character, references, episode objective, and continuity. Work with you on the script and storyboard, then track the selected clip for each shot. Start with imported footage, simple motion assets, or local scene renders as suitable for the chosen story. Different shots can use different tools.
- Assemble shot clips, narration or dialogue, sound, captions, and the planned game HUD. Review pacing, story clarity, and continuity. Record the approved ending and advance series state only when you approve it.
- Done when a 45–60 second pilot reaches human review with a clear hook and objective, a recurring character, a readable HUD, and an ending that can carry into the next episode. The five-second Flow preview is evidence for imported clip assembly, while this pilot exercises the broader path.

### 6. Make tools replaceable and connect extras when useful

- Make controller, editor or renderer, and shot provider choices explicit. Start with Codex and FFmpeg. Preserve the creative brief, shot and edit records, media references, and approvals across tool swaps. Add per-project defaults and per-shot overrides where relevant. Validate any new adapter with a real project action before treating it as interchangeable.
- Keep Claude as a future controller option, and support external editors and renderers according to their role and verified capabilities. Use manually imported shots for the initial entertainment route. Revisit Higgsfield, Seedance, Google, or another provider only when a project needs it. A paid request requires separate approval of the actual provider, model, inputs, and quoted or estimated cost. Track the provider job through delivery, and reconcile uncertain submissions before any retry.
- Use selected Notion material as a source for brief and idea intake. Verify the relevant child pages, preserve source links, and let you approve which ideas become projects. Add recurring discovery only after manual intake proves useful and avoids duplicate ideas.
- Publishing and phone backup are later decisions. Keep deliverables ready for review and manual export. Instagram and YouTube can be connected later if you choose an approval-based publishing flow.

## Next implementation batch

Start with the project record, a single production entry point, and the shared edit specification. Bring voiceover into the common render and export path, then extend the same path for transitions, graphics, and effects. Business prepares sourced graphics as assets. Entertainment prepares shots as assets. Each pilot can advance as its inputs become available.

Use the existing checks and one representative real run per profile. Verify that all three jobs go through the same editing and finishing steps. Exercise profile-specific preparation where relevant and fix gaps found by the pilots. Record what ran in the phase tracker.

You’ll be asked for personal footage and style references when ready, source material and draft claims for the business pilot, an entertainment concept or a choice from proposed concepts, and an editor choice when it is time to verify timeline handoff. Your creative and final approvals happen per project. The shared implementation can start with the inputs already available.
