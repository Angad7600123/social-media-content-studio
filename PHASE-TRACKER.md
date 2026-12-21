# Content studio phase tracker

Updated 19 December 2026. The original plan is in `n8n Social Media Automation Plan.md`; newer user decisions supersede its initial assumptions.

## Shared project update

The current plan uses a single editing pipeline for personal, business and entertainment profiles. The worker now provides persistent creative project records, version-checked updates, and a project edit endpoint backed by the existing renderer. The project record lists linked jobs and their states. A local run with the imported lightning clip reached preview and confirmed repeated edit requests reuse the same job. Revisions are linked to the original project; this linkage still needs a live project run. The shared voiceover form export remains to be published in n8n. Automatic project orchestration, editable effects and complete real pilots remain open.

## Latest real-video test

Google Flow generated a five-second vertical Omni 1.2 Flash clip of a person walking while lightning strikes in the distance. The user approved up to 15 Flow credits for the test. An earlier, different prompt was blocked and Google reported a refund. The completed clip has a visible Google watermark. It was downloaded and imported manually; Flow is not connected to n8n for automatic generation.

The imported clip was submitted through the existing n8n mixed-source assembly form and produced job `68072fb9-1584-470d-b477-2376ef0a9e83` in `needs_review`. Its local preview is `C:\Users\singh\Documents\n8n\studio-data\projects\68072fb9-1584-470d-b477-2376ef0a9e83\preview.mp4`. This establishes one real imported clip through assembly to preview, not automated Google generation, multiple-source assembly, an approved export, or the complete entertainment pipeline.

Google AI Studio created a free-tier API key on the selected account. The user deferred focus on video-generation billing. The Flow subscription and credits do not establish API billing. No Google API generation or API spend has been authorized.

Control is through an assistant-agnostic workflow in this project (Codex, Antigravity, or connected Gemini). n8n coordinates production. The standalone n8n chat was unpublished and archived. The user directs and approves creative choices; output targets a near-final, publishable vertical Reel (mixed photos + videos, voiceover, burned-in captions, audio polish). Automation uses Flow imports and local tools for now (no paid video-gen APIs). For Phone Media, wireless Tailscale is preferred over USB for ongoing shortlisting and cleanup review. `Social media account Mochi` is a normal Business account video folder. Publishing is deferred. Lumen is not an implementation target.

| Phase | Current state | Remaining acceptance work |
| --- | --- | --- |
| 1. Foundation | n8n and studio worker have run locally. | Confirm recovery and operational setup as needed. |
| 2. Media | Ingest, metadata, scene and transcript capabilities exist. | Validate with real footage when supplied. |
| 3. Personal reel | Planning, previews and export exist; earlier synthetic checks passed. | Produce and review a real reel; verify an editable timeline in a chosen editor. |
| 4. Review and revision | Revision and approval paths exist. | Verify a real targeted revision and preserve approval of the exact result. |
| 5. Business | Source records and explainer planning exist. | Complete graphics, source review and a real explainer. |
| 6. Entertainment | Story state, storyboard, narration and assembly components exist. | Connect and validate the complete creative-to-episode flow with real content. |
| 7. Premium generation | Higgsfield connected previously; Seedance 2.0 Mini chosen. Quote and approval paths prepared. | Verify current account, quote, approved real generation, download and assembly; no credit spend without approval. |
| 8. Discovery and publishing | A manual top-level Notion snapshot was captured. | Further discovery later; publishing explicitly deferred by user. |

Do not count prepared adapters or simulated checks as proof of a real end-to-end result. Preserve the user's creative decisions and do not assume the old offline-only proposal still applies.

On 19 December, added `/story/storyboards/{storyboard_id}/production`: Codex or n8n can inspect each storyboard position, generation candidates and their status, imported assets, narration and assembly jobs together. A real lightning-test storyboard and quoted shot appeared in this view. The view does not choose or submit shots.

Business: approved dossier claims or takeaways can now become vertical text-card video assets in the existing media catalogue. A local graphic render and ingest check passed; a real explainer and source review remain outstanding. These cards are not charts or diagrams.

Entertainment: an explicit mixed-source assembly endpoint accepts local/external-rendered media alongside downloaded generation shots while retaining provenance for provider shots. It uses the existing preview and approval flow. A single manually imported Flow clip has now reached preview as described above; an actual multi-source assembly remains unverified. For the earlier Higgsfield lightning test, the user approved a 5-credit quote and n8n attempted submission, but the worker received no usable job ID and marked the request reconciliation-required. The provider CLI subsequently showed an empty job list, a balance of 10 credits and no new transaction. Do not blindly resubmit; reconcile the uncertain attempt first.

The user checked that no lightning video appeared and approved one retry at 5 credits. That retry also returned no job ID (CLI exit code 3); the provider still listed no video and showed 10 credits with no new transaction. Both attempts remain reconciliation-required; no third submission is authorized. Provider stderr was not retained, so the underlying cause is not established.

Follow-up: the connected Higgsfield account reports the free plan. On 19 December the provider's [pricing information](https://higgsfield.ai/pricing.md) listed Seedance 2.0 Mini access with Starter and stated free-generation allowances are website-only. This is a plausible access limitation, not a confirmed diagnosis of the discarded error. The website also displayed a US availability restriction for this model; the cause and applicability to the user's account are not confirmed. Do not circumvent regional restrictions or assume an upgrade will resolve the failure.

The two existing n8n workflows were updated and republished, without adding workflows. The new business graphic form, mixed-source assembly form and original business review form returned HTTP 200. The mixed-source assembly form was subsequently used to create the single-clip Flow preview described above; business use and a multi-source assembly remain unverified.
