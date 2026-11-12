# 69. runtime@1.1: brand tokens, images and frame sequences

- Status: Accepted
- Date: 2026-11-06
- Refines: [ADR 0025](0025-narration-first-composition-contract.md), [ADR 0024](0024-deterministic-capture-through-web-animations-and-frozen-clock.md), [ADR 0026](0026-render-sandbox-design.md)

## Context

Compositions are written against `runtime@1` (`docs/render.md`), and AGENTS.md forbids editing a published runtime: a change is a new version. Phase 13 needs three capabilities the runtime lacks: brand colours and fonts ([ADR 0070](0070-brand-profiles-fonts-and-pronunciations.md)), still images (generated or stock, [ADR 0071](0071-scene-image-generation-providers.md) and [ADR 0072](0072-licensed-stock-media-and-attribution.md)) and short stock video clips. Rendering must stay deterministic: every frame is captured at a seeked time with a frozen clock, and the render sandbox blocks every request except the virtual runtime origin and `data:`. A `<video>` element cannot be seeked frame-exactly across Chromium versions and decodes on its own schedule, so it stays banned.

## Decision

- **A new runtime version.** `engine/render/runtime/v1_1` is served at `/v1.1/` on the virtual runtime origin. `runtime@1` stays byte-identical and its golden compositions must pass unchanged; the runtime manifest code serves several versions.
- **Brand tokens.** The composer injects `window.__brand`, which `base.css` maps to `--mo-*` colour variables and `--mo-font-heading` and `--mo-font-body`. The sixteen brand fonts are bundled under `v1_1/vendor/fonts` with their licence files ([ADR 0070](0070-brand-profiles-fonts-and-pronunciations.md)).
- **Media helpers with literal IDs.** `ctx.image(assetId)` places a static image and `ctx.sequence(assetId, {start, loop, fit})` plays a frame sequence. Scene static checks accept only literal asset IDs that are in the job's `available_assets`; any other ID is `asset_unknown`. Media outside the safe area is `media_safe_area_violation`.
- **Templates.** `Motionile.templates.logoReveal` and `Motionile.templates.endCard` build the reserved `brand-intro` and `brand-outro` scenes, and a watermark overlay is drawn by the runtime, so brand elements are code, not model output.
- **Assets only from the runtime origin.** The sandbox serves `https://runtime.motionile.local/assets/<renderId>/<assetId>/<variant>` only from files staged locally for that render. An unstaged path answers 404 and records a violation; the network block is unchanged and any outbound request still fails the render with `network_violation`.
- **Clips are pre-extracted frames.** A stock clip is decoded once, at the composition frame rate and target size, into WebP frames (ffmpeg `fps`, `scale` with `force_original_aspect_ratio=increase`, `crop`, libwebp, `image2pipe`), split at each `RIFF` header by the size field (https://developers.google.com/speed/webp/docs/riff_container, verified 2026-11-05) and stored as one private `frames.webps` asset. Capture awaits `window.__mo_seekMedia(t)` before every frame. `frame_index(t_ms, start_ms, fps, frame_count, loop)` exists in Python and in the runtime JavaScript and is parity-tested through a shared fixture.
- **When 1.1 is used.** The composer emits `runtime@1.1` only when the job has a brand profile or scene assets; every other job keeps `runtime@1`, so existing goldens and re-renders are unaffected.
- **One runtime version per document.** The sanitizer refuses a document that mixes runtime versions and any `/assets/` URL written into markup or CSS (`forbidden_url`); a composition reaches staged media only through `ctx.image`, `ctx.sequence` and `window.__brand`. Asset variants are `16x9`, `9x16`, `1x1`, `original` and `frame-<n>`, and the sandbox serves only WebP, PNG and JPEG files staged for that render. The render's `seek` awaits `window.__mo_seekMedia(t)` when the page defines it, so `runtime@1` capture is unchanged.
- **Reserved brand scenes.** `brand-intro` (`Motionile.templates.logoReveal`) and `brand-outro` (`Motionile.templates.endCard`) are scene IDs the storyboard may not use; the composer adds them when the brand enables an intro or end card, voicing writes silent audio for them, and their time counts toward the 120-second narration limit but not toward charged seconds.

## Consequences

- A re-render of the same job is frame-identical, because frames are decoded once and indexed by time, not played.
- Frame sequences cost memory; the runtime decodes lazily and clips are capped by `media.max_clip_seconds` (8).
- **UNVERIFIED:** whether ffmpeg reads an MP4 from `pipe:0` when the `moov` atom is at the end of the file; protocols.texi only notes that some output formats need a seekable protocol. If real Pexels or Pixabay files fail, the bounded bytes go to a private temporary file read with `-protocol_whitelist file` (https://raw.githubusercontent.com/FFmpeg/FFmpeg/master/doc/protocols.texi, verified 2026-11-05).
- `docs/render.md` documents the contract, the asset route, the new issue codes and the storage keys of section 11, in the same pull request.
