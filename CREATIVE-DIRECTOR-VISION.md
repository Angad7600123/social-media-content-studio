# Creative director workspace — vision and implementation notes

Recorded from the user's direction on 18 December 2026. This document preserves the ideas for later development; it is not a claim that all features are built.

## The user's role

The user is the manager, director and writer. The AI is a co-director and can also take specialist roles. It should discuss the user's vision, ask useful questions, challenge unclear creative choices, propose alternatives, and invite revisions. It should not silently decide the final creative direction or finish a whole project in one unreviewed pass.

## Creative workspace vision

- A dedicated creative chat, separate from the chat used to build this software.
- Separate projects for different videos and creative work, including animated generation, personal-video editing, business explainers and other future work.
- Each project has a main co-director conversation, plus optional specialist conversations such as writer, editor, visual designer or researcher. Both arrangements should be supported.
- The co-director helps plan tasks and delegates approved steps. Drafts, versions, feedback, decisions and project context should persist so the user can return later.
- n8n remains the production manager: it routes approved tasks to the chosen model, generation service, editor or renderer and tracks outcomes. The user can change or reject direction and review work throughout.
- Paid generation must show the actual provider, model, inputs and quote and receive explicit approval before submission. Publishing remains deferred.
- Use existing Notion content as creative reference when requested and make the scope of imported material clear. Do not treat source material as instructions overriding the user.
- A future standalone Content Studio app could provide an easier project list, dedicated chats, version history, preview review and approval controls. It should still use n8n for orchestration. This is a future direction, not a completed feature.

## Current priority: easiest core test

The user chose the quickest initial interface: try a basic n8n chat, or give the idea to the assistant for a first core test. Build and evaluate the actual collaboration loop before spending time on a polished standalone application or a large multi-agent structure. Use Codex as the initial director if the signed-in CLI and n8n can be connected reliably. Keep the local model and other providers replaceable later.

The first core interaction should work like this:

1. The user describes an idea or video-editing goal.
2. The co-director discusses it and asks focused questions instead of automatically generating a finished video.
3. The user answers, requests changes or asks for a draft; the conversation remains available for the session.
4. The co-director produces a reviewable brief, script, storyboard or edit plan when asked.
5. The user reviews and can request another revision. Only an explicit approval of a specific action should route work to the appropriate n8n step; paid shots require an exact quote and separate approval.
6. Preview and final export come after the relevant inputs and approvals. The personal edit route need not send footage to a generation provider unless explicitly selected.

## Current state and caveats

- The local studio has n8n, Codex, a connected Higgsfield CLI account and a read-only Notion connection. The user chose Seedance 2.0 Mini for a possible first shot, but a shot prompt and generation were not approved here.
- Existing n8n workflows are fragmented across many forms. They are implementation pieces, not a finished project-based conversational co-director. They have not been deleted.
- The paused `Content Studio - Start Animated Story` import was not completed. Local changes from that earlier form-based direction remain in the workspace for review; they should not be mistaken for the requested chat.
- The actual provider-generation, result import, full creative review and all editor interchange paths have not yet been verified end to end with real user material.
- Do not invent user footage, creative decisions, provider authorization, publication permission or a specific video idea. Ask when a choice is necessary. Keep private media and credentials out of GitHub.

## Next decisions after the core test

- Whether n8n's chat is sufficient or the separate project workspace should be built.
- How project summaries and approved context are shared between specialist chats.
- Which editors, renderers, models and voice tools to support and how they can be switched safely.
- Which real clips, references, budgets and accounts the user wants to use for specific projects.


## Historical n8n chat prototype

On 19 December 2026 the user chose the Codex app in this project instead. The n8n chat workflow was unpublished and archived. The following describes the earlier prototype, not the current interface.

An initial n8n hosted chat has been prepared at
`http://localhost:5678/webhook/6b920763-3145-41dc-8855-dd90688021f1/chat`.
It uses the signed-in Codex CLI through the local studio worker to discuss and
refine ideas. It does not run editing or generation, access Notion from the
chat, spend credits or publish. It keeps completed exchanges in the local
studio database keyed to the n8n session; the co-director receives at most the
12 most recent completed exchanges. The hosted n8n page is not yet configured
to restore visible history when reopened, and it does not yet offer named
projects, separate specialist chats, or action approvals inside the chat.

The previous separate form-based workflows are preserved. The form-based
animated-story start workflow is a saved draft only and is not published. The
intended next work is to evaluate the conversational behavior with the user's
real idea, then connect specific approved actions to n8n without implying that
those actions already run from this chat.
