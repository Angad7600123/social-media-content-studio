# Content studio phase tracker

Updated 19 December 2026. The original plan is in `n8n Social Media Automation Plan.md`; newer user decisions supersede its initial assumptions.

Control is through the Codex app in this project. n8n coordinates production. The standalone n8n chat was unpublished and archived. The user directs and approves creative choices; paid Higgsfield generation requires approval of the specific quote. Publishing is deferred. Cloud use for creative context is allowed. Lumen is not an implementation target.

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

On 19 December, added `/story/storyboards/{storyboard_id}/production`: Codex or n8n can inspect each storyboard position, generation candidates and their status, imported assets, narration and assembly jobs together. The worker exposes it after restart. It has not yet been exercised with a real storyboard; it does not choose or submit shots. No paid generation has been run.
