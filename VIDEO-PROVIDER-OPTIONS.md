# Video provider options

Checked 19 December 2026. Prices, account access, region restrictions and model availability can change. Confirm the exact request before generation; a quote is not a successful generation.

## Test outcome and Google API route

The user's Pro account generated one five-second, 720p vertical Omni 1.2 Flash Flow clip showing a person walking with distant lightning. The approved allowance was up to 15 Flow credits. The clip has a visible watermark and was manually downloaded and imported into n8n's local assembly path; the resulting preview awaits review. This does not establish automated Flow integration or API access.

The [Google Omni API documentation](https://aistudio.google.com/docs/omni) describes asynchronous Gemini Omni video generation through the Gemini Developer API. The [API pricing page](https://aistudio.google.com/docs/pricing#gemini-omni-1.2-flash) lists separately billed API usage; a Flow subscription and Flow credits are not API credits. Google AI Studio requested an eligibility declaration and acceptance of terms before creating a free key on the selected account. Whether a billing-enabled project and the necessary model access exist remains unverified. No API spending has been approved.

Any eventual adapter needs an explicit per-request user approval, a clearly labelled cost estimate rather than a guaranteed cap, secure credential handling, durable provider job tracking, and reconciliation rather than automatic resubmission after an uncertain request. Large video responses and credentials should stay out of n8n execution logs. Confirm current model availability and pricing before implementing or submitting requests.

## Google Flow: low-cost manual test

The signed-in Google account showed 50 daily Flow credits, and its account panel stated visible watermarking is required in its detected region. [Google's credit guide](https://support.google.com/flow/answer/16526234) says non-Ultra users can use Veo 3.1 Lite for 10 credits per 4-, 6- or 8-second 720p generation. Eligibility and current cost must be checked on the actual screen. Google says free users can be restricted at peak times.

Flow is a web product, not a proven n8n integration. Its daily website credits should not be assumed to apply to Google's separate API. Google Flow uses Veo, not Seedance. The Flow privacy notice says Google stores prompts, uploads and outputs and may use them to improve products, with a setting to disable improvement use.

## fal: programmable Seedance

The [fal Seedance 2.0 Mini endpoint](https://fal.ai/models/bytedance/seedance-2.0/mini/text-to-video) lists roughly $0.0721/second at 480p and $0.1547/second at 720p, token-based. At those approximate rates, five seconds costs roughly $0.36 or $0.77 respectively. The [API documentation](https://fal.ai/models/bytedance/seedance-2.0/mini/text-to-video/api) describes a keyed API and queued jobs. Account eligibility, region restrictions, billing setup, minimum funding and actual request cost remain unverified. No fal credentials are configured and no adapter has been implemented.

## Higgsfield: current issue

The account reports free plan and 10 credits. Two attempts at an approved 5-credit Seedance 2.0 Mini shot returned no job ID; account history and balance did not show a new job or deduction at last check. Both records require reconciliation and should not be automatically retried. [Higgsfield pricing](https://higgsfield.ai/pricing.md) lists Mini under Starter. The site displayed a US availability restriction; the reason for the failed CLI calls remains unconfirmed.

## Selection and approval

For automated Seedance generation, fal is a candidate, subject to account and payment setup and a separate cost approval. Flow has been used manually for one imported clip, but neither provider has been validated as an automated end-to-end generation route in this studio. Preserve provider/model choices per shot and never silently reroute or spend on another provider.

## Model comparison, 19 December 2026

[Arena's text-to-video leaderboard](https://arena.ai/leaderboard/video/text-to-video), based on blind user preferences and dated 16 December, placed Muse Video 2 first, Gemini Omni 1.2 Flash second, Kling 4.0 fifth, Seedance 2.5 seventh and Seedance 2.0 eighth. These rankings are useful indicators, not guarantees for a specific prompt; mini, fast and full variants are not interchangeable.

- Google Flow Omni Flash 1.2: [Google's guide](https://support.google.com/flow/answer/16526234) lists 3 daily credits/second at 720p for videos up to 10 seconds for non-Ultra users; the observed account had 50 credits. A 5-second clip would be 15 credits if that rate applies. Flow has web usage limits and the observed account required visible watermarking. No automated Flow integration is established.
- Google Veo 3.1 Lite: same guide lists 10 Flow credits for a 4-, 6- or 8-second 720p clip for non-Ultra users. Separately, [fal's API](https://fal.ai/models/fal-ai/veo3.1/lite) lists $0.03/s without audio or $0.05/s with audio at 720p; check allowed durations. API billing and Flow credits are separate.
- Seedance 2.0 Mini: [fal](https://fal.ai/models/bytedance/seedance-2.0/mini/text-to-video) estimates $0.0721/s at 480p and $0.1547/s at 720p, token billed; about $0.36 or $0.77 for 5 seconds. Supports audio. Mini is distinct from the higher-ranked standard versions.
- Kling 2.6 Pro: [fal](https://fal.ai/models/fal-ai/kling-video/v2.6/pro/text-to-video) lists $0.07/s without audio and $0.14/s with audio, or $0.35/$0.70 for five seconds. Different from the higher-ranked Kling 4.0.
- Wan 2.6: [fal](https://fal.ai/wan-2.6) lists $0.10/s at 720p, roughly $0.50 for five seconds, with different reference options. Different from the higher-ranked Wan 3.0.

fal endpoints are candidates for a common API adapter; actual access, account funding, region, exact cost, safety and performance have not been verified. None has been connected to this studio yet. Google Flow credits are not API credits.
