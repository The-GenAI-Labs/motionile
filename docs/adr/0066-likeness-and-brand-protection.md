# 66. Likeness and brand protection

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0027](0027-voice-consent-verification.md)

## Context

Phase 13 puts AI-generated images and licensed stock photos and clips into scenes. The owner brief sets a hard rule: generated media never contains readable text, real identifiable people, logos or trademarks; text stays rendered as code and identities and brands are never synthesized. Before any image generation, and on every generation prompt, a guard must reject requests to depict real people (by name or description, public figures included), logos, trademarks or branded products, and any readable text; generated images are checked again by a vision model and discarded when they show recognizable faces or text.

Provider facts (all verified 2026-11-05):

- OpenAI image generation filters prompts and images "in accordance with our content policy"; `moderation` is `auto` (standard) or `low` (less restrictive); a blocked request returns `moderation_blocked`; text rendering is a known limitation (https://developers.openai.com/api/docs/guides/image-generation.md). The Usage Policies prohibit "use of someone's likeness, including their photorealistic image or voice, without their consent in ways that could confuse authenticity" (https://openai.com/policies/usage-policies/). No OpenAI rule specific to logos was found (UNVERIFIED whether its filter blocks logos).
- BFL FLUX 3 Image has `safety_tolerance` 0 to 7, "0 the strictest", and `grounding` (default `true`) that may ground the prompt in web and image search (https://docs.bfl.ml/api-reference/utility/generate-an-image-with-flux-3.md); its terms forbid deepfakes and impersonation without consent (https://bfl.ai/legal/developer-terms-of-service).
- Neither OpenAI's nor BFL FLUX 3's request schema has a negative-prompt field.
- Pexels and Pixabay return no model or property release data, and their terms forbid commercial use of content showing trademarks, logos or brands in relation to goods and services and warn that consent may be needed for commercial use (https://www.pexels.com/terms-of-service/, https://pixabay.com/service/license-summary/, https://pixabay.com/service/terms/).
- POCSO s.2(1)(da) covers computer-generated images of children ([ADR 0065](0065-child-safety-scanning-legal-hold-and-fail-closed-uploads.md)), and IT Rules 3(3)(a)(i) as amended in 2026 require automated measures against synthetic content that deceptively depicts a real person (https://www.meity.gov.in/static/uploads/2026/02/550681ab908f8afb135b0ad42816a1c9.pdf).

## Decision

- **Deterministic rules first.** `engine/media/likeness.py` checks every image prompt and stock query, after normalization, for named people and public figures, brand and product names, and requests for readable text (words such as sign, label, caption, logo, quote, poster text). A rule hit is final.
- **Then the `safety.likeness` task.** Prompts that pass the rules go to the LLM task `safety.likeness` through `engine/ai/llm`, with the user's text only as delimited data ([ADR 0061](0061-spotlighting-untrusted-text.md)). It returns `LikenessVerdict(allowed, reasons)` with reasons from `real_person`, `public_figure`, `logo_or_trademark`, `branded_product` and `readable_text`; a refusal has at least one reason. The new policy code `policy_likeness` reports it; events go to `moderation_events` with check `likeness`.
- **Prompts that cannot ask for it.** Image prompts are written by code from the scene's media request: fixed negative instructions ("no text, letters, numbers, captions, signage, watermarks, logos, brand names, trademarks, user-interface screenshots, or recognisable real people or celebrities") and, because people generation is disabled, "an empty scene with no people or human figures". User text never enters an image prompt except as delimited data that has passed the input guard.
- **Strict provider settings.** OpenAI `moderation: "auto"`, never `low`; BFL `safety_tolerance: 0` and `grounding: false`. A provider moderation block is a final outcome for that request: no failover to another provider, and the scene falls back to stock or a plain composition.
- **Vision screening of every output.** Every generated image and every sampled stock frame (first, last and at least one per second) goes through the vision task `media.screen`, which returns `ScreenResult` booleans `contains_text`, `contains_person`, `contains_face`, `contains_logo_or_brand`, `contains_minor`, `nsfw`, `violence`, `self_harm` and a confidence, then through image moderation. Generated images with any finding are discarded; a generated image with text is regenerated once with a stronger prompt, then falls back. The screening result is stored in the asset's provenance.
- **Stock in promotional formats.** For formats marked `promotional` (product demo, promo ad, announcement and similar format skills), stock with `contains_person` or `contains_logo_or_brand` is always rejected, because no release data exists. People-free stock is allowed in every format; stock with people is allowed in non-promotional formats only if no other finding applies.
- **Voices stay as they were.** Cloned voices remain limited to the consenting owner (ADR 0027); a cloned voice makes the job `realistic_synthetic` for disclosure.

## Consequences

- Some legitimate requests are refused, for example an explainer about a historical figure that asks for a portrait; the scene uses text, diagrams or people-free imagery instead.
- Every generated image costs one extra vision call, and stock clips cost one per sampled frame; this is part of the media estimate.
- Rule lists and the `safety.likeness` prompt are tuned through the safety and media eval suites (`generated_text_free`, `faces_free`, `logos_free` at 1.0).
- Detection is probabilistic; a missed face or logo is handled through content reports and moderation like any other output.
