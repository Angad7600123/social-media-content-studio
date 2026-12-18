# Video provider options

Checked 19 December 2026. Prices, account access, region restrictions and model availability can change. Confirm the exact request before generation; a quote is not a successful generation.

## Google Flow: low-cost manual test

The signed-in Google account showed 50 daily Flow credits, and its account panel stated visible watermarking is required in its detected region. [Google's credit guide](https://support.google.com/flow/answer/16526234) says non-Ultra users can use Veo 3.1 Lite for 10 credits per 4-, 6- or 8-second 720p generation. Eligibility and current cost must be checked on the actual screen. Google says free users can be restricted at peak times.

Flow is a web product, not a proven n8n integration. Its daily website credits should not be assumed to apply to Google's separate API. Google Flow uses Veo, not Seedance. The Flow privacy notice says Google stores prompts, uploads and outputs and may use them to improve products, with a setting to disable improvement use.

## fal: programmable Seedance

The [fal Seedance 2.0 Mini endpoint](https://fal.ai/models/bytedance/seedance-2.0/mini/text-to-video) lists roughly $0.0721/second at 480p and $0.1547/second at 720p, token-based. At those approximate rates, five seconds costs roughly $0.36 or $0.77 respectively. The [API documentation](https://fal.ai/models/bytedance/seedance-2.0/mini/text-to-video/api) describes a keyed API and queued jobs. Account eligibility, region restrictions, billing setup, minimum funding and actual request cost remain unverified. No fal credentials are configured and no adapter has been implemented.

## Higgsfield: current issue

The account reports free plan and 10 credits. Two attempts at an approved 5-credit Seedance 2.0 Mini shot returned no job ID; account history and balance did not show a new job or deduction at last check. Both records require reconciliation and should not be automatically retried. [Higgsfield pricing](https://higgsfield.ai/pricing.md) lists Mini under Starter. The site displayed a US availability restriction; the reason for the failed CLI calls remains unconfirmed.

## Selection and approval

For the current lightning test, Google Flow is a potential free-account website route. For automated Seedance generation, fal is a candidate, subject to account and payment setup and a separate exact-cost approval. Neither alternative has been validated end to end in this studio. Preserve provider/model choices per shot and never silently reroute or spend on another provider.
