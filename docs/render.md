# Render engine

This is the reference for the render pipeline: the composition contract, the `runtime@1` API, its `runtime@1.1` extension (brand tokens, bundled brand fonts, scene images and frame sequences) and its `runtime@1.2` extension (the library registry, time adapters, loop traps, runtime components and curated assets) that Phase 9's generator and the MCP clients write against, the determinism rules, the sanitizer, the sandbox and the validator with every error code, the pipeline and its stages, the storage layout, media delivery and the benchmark. Audio (providers, alignment, caching, mixing, loudness, subtitles) is in [`audio.md`](audio.md).

Decisions behind it: [ADR 0021](adr/0021-renders-as-an-aggregate.md) (renders), [0024](adr/0024-deterministic-capture-through-web-animations-and-frozen-clock.md) (determinism), [0025](adr/0025-narration-first-composition-contract.md) (contract), [0026](adr/0026-render-sandbox-design.md) (sandbox), [0028](adr/0028-media-delivery-and-microphone-policy.md) (delivery), 0069 (`runtime@1.1`), 0070 (brand profiles and fonts), [0076](adr/0076-runtime-library-registry.md) (library registry), [0077](adr/0077-one-master-clock-and-loop-traps.md) (one master clock and loop traps), [0078](adr/0078-components-over-raw-library-code.md) (components), [0079](adr/0079-react-not-adopted.md) (React not adopted) and [0080](adr/0080-curated-runtime-assets-only.md) (curated runtime assets). Every registry library is described in [`render-libraries.md`](render-libraries.md) and every component in [`render-components.md`](render-components.md).

## 1. How a render works

```
composition HTML + narration (text per scene, or uploaded audio per scene) + options
  → prepare    fetch, sanitize, static contract checks (scene elements against the narration scenes)
  → voicing    synthesize narration per scene (through tts_cache) or probe uploaded audio, assemble window.__narration
  → mixing     concatenate scene audio, optional music with ducking, two-pass loudness to -16 LUFS, AAC 48 kHz
  → capturing  browser validation against the real narration, then per aspect frame by frame in a network-isolated Chromium, streamed to ffmpeg as segments
  → encoding   join segments, mux audio, optional subtitle burn-in, probe and verify
  → finalizing thumbnails, subtitles, upload, renditions
```

The same composition renders to 16:9, 9:16 and 1:1 by changing the viewport. Narration comes first; the composition builds its timeline from the real scene durations and word timings, so animation matches the audio by construction.

## 2. The composition document

A composition is one self-contained HTML document of at most 1 MB.

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <title>Kinetic headline</title>
    <link rel="stylesheet" href="https://runtime.motionile.local/v1/base.css" />
    <style>
      .headline {
        font-size: var(--mo-text-title);
        font-weight: 700;
        text-align: center;
      }
      .headline .word {
        display: inline-block;
        margin-inline: 0.12em;
      }
    </style>
    <script src="https://runtime.motionile.local/v1/gsap/gsap.min.js"></script>
    <script src="https://runtime.motionile.local/v1/motionile.js"></script>
  </head>
  <body>
    <main class="mo-stage">
      <section class="mo-scene mo-center" data-scene="intro">
        <h1 class="headline" id="headline"></h1>
      </section>
    </main>
    <script>
      Motionile.composition({
        aspects: ["16:9", "9:16", "1:1"],
        scenes: [
          {
            id: "intro",
            build(ctx) {
              const headline = ctx.root.querySelector("#headline");
              const nodes = ctx.words.map((word) => {
                const span = document.createElement("span");
                span.className = "word";
                span.textContent = word.text;
                headline.append(span);
                return span;
              });
              nodes.forEach((node, index) => {
                ctx.timeline.from(
                  node,
                  { opacity: 0, y: 48, duration: 0.35, ease: "power3.out" },
                  ctx.at(index),
                );
              });
            },
          },
        ],
      });
    </script>
  </body>
</html>
```

## 3. `runtime@1`

Served only from local files at the virtual origin `https://runtime.motionile.local/v1/`. The renderer answers these requests itself; nothing is fetched from the network.

| Path                                                                                                                                          | Contents                                                                                                             |
| --------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `gsap/gsap.min.js`                                                                                                                            | GSAP core                                                                                                            |
| `gsap/TextPlugin.min.js`, `SplitText.min.js`, `DrawSVGPlugin.min.js`, `MorphSVGPlugin.min.js`, `MotionPathPlugin.min.js`, `CustomEase.min.js` | The plugins compositions may use. `motionile.js` registers every plugin that is loaded.                              |
| `gsap/LICENSE.md`                                                                                                                             | GSAP's license, shipped with the bundle. The pinned version is recorded in `engine/render/runtime/v1/manifest.json`. |
| `fonts/fonts.css` and `fonts/*.woff2`                                                                                                         | Geist, Geist Mono and Noto Sans (Latin), Noto Sans Devanagari for Hindi. `base.css` imports `fonts.css`.             |
| `base.css`                                                                                                                                    | Brand tokens, safe-area variables, layout primitives, typography scales per aspect                                   |
| `motionile.js`                                                                                                                                | The `window.Motionile` API below                                                                                     |

The fonts ship their Latin and Devanagari subsets only, so a glyph outside them (arrows, box drawing) falls back to a system font; draw such symbols with SVG or CSS. The font families are `Geist`, `Geist Mono`, `Noto Sans` and `Noto Sans Devanagari`. `base.css` sets `font-family: "Geist", "Noto Sans", "Noto Sans Devanagari", sans-serif` on the stage.

### 3.1 Tokens in `base.css`

Colors: `--mo-bg` (page), `--mo-surface`, `--mo-elevated`, `--mo-border`, `--mo-text-muted`, `--mo-text-secondary`, `--mo-text`, `--mo-accent`, `--mo-danger`, `--mo-success`. They carry the brand palette of `docs/context.md` section 2. A composition uses these and never raw colors for text on the stage background.

Type scale in pixels at the native viewport, by aspect (`html[data-aspect]`):

| Token                | 16:9 | 9:16 | 1:1 |
| -------------------- | ---- | ---- | --- |
| `--mo-text-small`    | 28   | 34   | 30  |
| `--mo-text-body`     | 36   | 44   | 40  |
| `--mo-text-subtitle` | 48   | 60   | 54  |
| `--mo-text-title`    | 72   | 88   | 80  |
| `--mo-text-display`  | 120  | 140  | 128 |
| `--mo-text-code`     | 30   | 34   | 32  |

The minimum rendered text size is the value of `--mo-text-small` for the aspect. Text below it fails validation with `font_too_small`.

Safe areas in pixels at the native viewport. The bottom inset reserves the caption band that burned-in subtitles use.

| Aspect | Viewport    | Left and right | Top | Bottom |
| ------ | ----------- | -------------- | --- | ------ |
| 16:9   | 1920 × 1080 | 96             | 64  | 160    |
| 9:16   | 1080 × 1920 | 72             | 160 | 420    |
| 1:1    | 1080 × 1080 | 72             | 72  | 200    |

They are exposed as `--mo-safe-left`, `--mo-safe-right`, `--mo-safe-top`, `--mo-safe-bottom`, plus `--mo-unit` (1% of the shorter side) for proportional spacing.

### 3.2 Layout primitives

`.mo-stage` fills the viewport, hides overflow and is a size container named `stage`, so `@container stage (aspect-ratio < 1)` styles portrait layouts and `(aspect-ratio <= 1)` portrait and square layouts. `.mo-scene` is absolutely positioned over the full stage and starts hidden; the runtime shows a scene only during its time range by setting `data-mo-active` on it (an inactive scene is `visibility: hidden !important`, so it keeps its layout and a builder can measure it). `.mo-safe` positions its box inside the safe area. `.mo-center`, `.mo-stack`, `.mo-row`, `.mo-split` (two columns in landscape, stacked in portrait and square through `@container stage (aspect-ratio <= 1)`), `.mo-card`, `.mo-code` and the text classes `.mo-title`, `.mo-body`, `.mo-caption`, `.mo-muted`, `.mo-accent` complete the set.

## 4. `window.__narration`

The renderer injects this object before any page script runs. Times are integer milliseconds.

```json
{
  "version": 1,
  "totalDurationMs": 7210,
  "scenes": [
    {
      "id": "intro",
      "index": 0,
      "startMs": 0,
      "durationMs": 3610,
      "text": "Every video begins with a question.",
      "words": [
        {
          "index": 0,
          "text": "Every",
          "startMs": 0,
          "endMs": 310,
          "sceneStartMs": 0,
          "sceneEndMs": 310
        },
        {
          "index": 1,
          "text": "video",
          "startMs": 310,
          "endMs": 640,
          "sceneStartMs": 310,
          "sceneEndMs": 640
        }
      ]
    }
  ]
}
```

A scene's `durationMs` is its audio duration plus the padding setting (no padding after the last scene). `startMs` of a scene is the sum of the previous durations. `startMs` and `endMs` of a word are absolute; `sceneStartMs` and `sceneEndMs` are relative to the scene start. `totalDurationMs` is the sum of the scene durations and excludes the tail.

## 5. `Motionile.composition`

```js
Motionile.composition({ scenes, aspects });
```

- `aspects`: the aspects the composition supports, a non-empty subset of `"16:9"`, `"9:16"`, `"1:1"`. A render option that asks for another aspect fails with `aspect_unsupported`.
- `scenes`: an array of `{ id, build }`. `id` equals a narration scene ID and the `data-scene` attribute of one element; the order equals the narration order. `build(ctx)` fills `ctx.timeline`.

The call validates its argument and returns at once; it throws if called twice. The build itself is asynchronous: it waits for the fonts, reads `window.__narration`, creates one child timeline per scene sized to the scene's duration, calls (and awaits) each builder, adds the child timelines to a master timeline at the scene starts, pads the master to the narration duration, pauses every timeline and Web Animation and publishes the globals below. `window.__ready` is set synchronously and settles when the build ends, so fonts are loaded before a builder measures anything. A scene's absolute start is `window.__narration.scenes[ctx.index].startMs`; CSS delays need it.

### 5.1 The scene context

All times in `ctx` are **seconds relative to the scene start**, because GSAP uses seconds.

| Member                | Meaning                                                                                                                                                                                                                                 |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ctx.id`, `ctx.index` | Scene ID and zero-based position                                                                                                                                                                                                        |
| `ctx.root`            | The scene element (`[data-scene]`)                                                                                                                                                                                                      |
| `ctx.duration`        | Scene duration in seconds, including trailing padding                                                                                                                                                                                   |
| `ctx.text`            | The scene's narration text                                                                                                                                                                                                              |
| `ctx.words`           | Array of `{ index, text, start, end }` in seconds                                                                                                                                                                                       |
| `ctx.at(target)`      | Start time of a word. `target` is a word index, or a string matched case-insensitively against word text (first match; `at("word", 2)` takes the third match). It throws when nothing matches, which fails the render with `page_error` |
| `ctx.end(target)`     | End time of a word, with the same lookup                                                                                                                                                                                                |
| `ctx.aspect`          | `"16:9"`, `"9:16"` or `"1:1"`                                                                                                                                                                                                           |
| `ctx.stage`           | `{ width, height }` in pixels                                                                                                                                                                                                           |
| `ctx.safeArea`        | `{ x, y, width, height }` in pixels inside the stage                                                                                                                                                                                    |
| `ctx.timeline`        | The scene's child GSAP timeline, time zero at the scene start                                                                                                                                                                           |

A builder runs once per page load, and the page is loaded once per aspect, so a builder may branch on `ctx.aspect`.

### 5.2 Globals

| Global                 | Contents                                                                                                                                                              |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `window.__timeline`    | The paused master timeline, set when the build ends                                                                                                                   |
| `window.__composition` | `{ version: 1, durationMs, aspects, scenes: [{ id, startMs, endMs, contentEndMs }] }`. `contentEndMs` is where the scene's own animations end, for the overflow check |
| `window.__ready`       | A promise that resolves when fonts are loaded, images are decoded and the timeline is built; it rejects when the build throws                                         |

`<html data-aspect>` carries the aspect from the first byte of the document.

### 5.3 Rules a composition must follow

These are documented, and the sanitizer, the sandbox or the validator enforces each one.

1. Exactly one `Motionile.composition` call (`composition_missing`, `composition_multiple`).
2. Scripts and styles load only from `https://runtime.motionile.local/v1/`; images only as `data:` URIs or runtime assets; no `<iframe>`, `<object>`, `<embed>`, `<form>`, `<base>`, `<audio>`, `<video>` (`forbidden_element`, `forbidden_url`).
3. No network, storage, worker, navigation or permission APIs: no `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `navigator.sendBeacon`, `Worker`, service workers, `localStorage`, `indexedDB`, `window.open`, `location` changes, WebRTC (`script_api`, `network_violation`).
4. Every scene's animations fit inside its duration (`scene_overflow`).
5. Animation is a function of time only. Use GSAP tweens on the scene timeline, or CSS animations, CSS transitions and the Web Animations API that are in effect from the first frame. All of them are seeked to the global composition time, so an `animation-delay` is measured from time zero of the document and must include the scene's start. Do not start animations from timeline callbacks, and keep callbacks idempotent functions of time (`non_deterministic_state`).
6. Do not read `Date`, `performance.now` or `Math.random` for anything visible. Time is frozen and `Math.random` is seeded, but a render must not depend on them.
7. Text stays inside its box, inside the safe area, never overlaps other text, is at least `--mo-text-small`, meets WCAG AA contrast and stays on screen (`text_overflow`, `safe_area_violation`, `text_overlap`, `font_too_small`, `contrast_low`, `element_offscreen`).
8. Do not rely on scene order in the DOM for layout; scenes are stacked and shown one at a time.

## 5a. `runtime@1.1`

`runtime@1.1` is served at `https://runtime.motionile.local/v1.1/`. It is a superset of `runtime@1`: a `runtime@1` composition keeps working when it is switched to `/v1.1/`, and `runtime@1` itself is unchanged byte for byte (files, manifest and goldens). A document loads every runtime script and stylesheet from one version; mixing `/v1/` and `/v1.1/` fails the sanitizer with `forbidden_url`. The composer (`engine/ai/scenes/composer.py`) writes `/v1/` unless the job has a brand profile or scene assets, and then writes `/v1.1/`.

The bundle lives in `engine/render/runtime/v1_1` (`base.css`, `motionile.js`, `fonts/fonts.css`, `vendor/fonts/*`, `manifest.json`). GSAP, its licence and the four `runtime@1` fonts are served from the immutable `v1` files, so this manifest lists sources relative to the runtime package. `python -m motionile.engine.render.runtime` rewrites both manifests, and a unit test fails when a committed manifest differs from a fresh build.

### 5a.1 Brand tokens

When the render has a brand profile, the renderer injects `window.__brand` (frozen, before any page script): the `BrandTokens` document of `engine/brand` in camelCase (`palette`, `headingFamily`, `bodyFamily`, `logo`, `watermark`, `intro`, `endCard`, `captionStyle`) plus `credits`, the stock attribution lines for the end card. `motionile.js` maps it to custom properties on `<html>` as it loads, and `base.css` reads them with the `runtime@1` values as fallbacks:

| Brand field                                                                 | Property set by the runtime                                                                                                            | Token in `base.css`                                                                              |
| --------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `palette.background`, `surface`, `text`, `mutedText`, `accent`, `secondary` | `--mo-brand-background`, `--mo-brand-surface`, `--mo-brand-text`, `--mo-brand-muted-text`, `--mo-brand-accent`, `--mo-brand-secondary` | `--mo-bg`, `--mo-surface`, `--mo-text`, `--mo-text-muted`, `--mo-accent`, `--mo-secondary` (new) |
| Derived: 60 % text with 40 % muted text; surface with 6 % and 16 % text     | `--mo-brand-text-secondary`, `--mo-brand-elevated`, `--mo-brand-border`                                                                | `--mo-text-secondary`, `--mo-elevated`, `--mo-border`                                            |
| `headingFamily`, `bodyFamily`                                               | `--mo-brand-font-heading`, `--mo-brand-font-body` (`"<family>", "Noto Sans", "Noto Sans Devanagari", sans-serif`)                      | `--mo-font-heading` (`.mo-title`, `.mo-heading`), `--mo-font-body` (= `--mo-font`)               |

Colours must be `#RRGGBB` and families must match `^[A-Za-z0-9][A-Za-z0-9 ]{0,79}$`; otherwise the runtime ignores the field. With a brand, the composer omits the style skill's token overrides so the brand palette wins; the validator still checks contrast on rendered pixels. New classes: `.mo-heading`, `.mo-secondary`, `.mo-media`, `.mo-media-fill`. Every `.mo-scene` is `isolation: isolate` in `runtime@1.1`, so a background image at `z-index: -1` stays above the scene's own background and below its content.

### 5a.2 Bundled brand fonts

Twenty families are bundled and served from the virtual origin with `font-display: block`; all 41 faces (about 2.0 MB) load before `__ready` resolves. The sixteen added families total 1,807,244 bytes of woff2. Sources are the official npm packages `@fontsource/*` and `@fontsource-variable/*` 5.3.0, verified on 2026-11-06 against the npm registry with its SHA-512 integrity values. Each family ships its package `LICENSE` as `fonts/LICENSE-<key>.txt`.

| Key                                                        | Family                                             | Category               | Scripts           | Files                           |
| ---------------------------------------------------------- | -------------------------------------------------- | ---------------------- | ----------------- | ------------------------------- |
| `geist`, `geist-mono`, `noto-sans`, `noto-sans-devanagari` | Geist, Geist Mono, Noto Sans, Noto Sans Devanagari | sans, mono, sans, sans | as in `runtime@1` | the `runtime@1` variable files  |
| `poppins`                                                  | Poppins                                            | sans                   | Latin, Devanagari | static 400, 500, 600, 700       |
| `mukta`, `hind`                                            | Mukta, Hind                                        | sans                   | Latin, Devanagari | static 400, 600, 700            |
| `anek-devanagari`                                          | Anek Devanagari                                    | sans                   | Latin, Devanagari | variable 100 to 800             |
| `baloo-2`, `teko`                                          | Baloo 2, Teko                                      | display                | Latin, Devanagari | variable 400 to 800, 300 to 700 |
| `noto-serif-devanagari`                                    | Noto Serif Devanagari                              | serif                  | Latin, Devanagari | variable 100 to 900             |
| `inter`, `dm-sans`, `montserrat`, `space-grotesk`          | Inter, DM Sans, Montserrat, Space Grotesk          | sans                   | Latin             | variable                        |
| `oswald`, `bebas-neue`                                     | Oswald, Bebas Neue                                 | display                | Latin             | variable 200 to 700, static 400 |
| `fraunces`, `noto-serif`, `roboto-slab`                    | Fraunces, Noto Serif, Roboto Slab                  | serif                  | Latin             | variable 100 to 900             |

All are SIL OFL 1.1 except Roboto Slab (Apache License 2.0). None declares a Reserved Font Name. Fontsource files are subsets, which the OFL treats as Modified Versions, so families with a Reserved Font Name are never bundled: Playfair Display, Lora, Merriweather, DM Serif Display, and Source Serif 4, whose font copyright in `google/fonts` `ofl/sourceserif4/METADATA.pb` reserves "Source" (Noto Serif replaces it). Latin-only families fall back to Noto Sans Devanagari for Hindi. `manifest.json` has a `fonts` section (`verifiedOn`, the `latin` and `devanagari` unicode ranges, and per family `key`, `family`, `category`, `scripts`, `weights`, `isVariable`, `license`, `licenseUrl`, `licensePath`, `upstreamUrl`, `package`, `version`, `reservedFontName`, `sortOrder`, and `files` with `path`, `script`, `weight` and `sha256`). `scripts/seed_brand_fonts.py` seeds `brand_fonts` from it.

### 5a.3 Scene media

The renderer injects `window.__media`: `{ renderId, assets: { "<assetId>": { kind, role, altText, width, height, variants | fps, frameCount, durationMs } }, logo }`. Builders reach it only through the scene context:

| Member                                        | Meaning                                                                                                                                                                                                                                                                                              |
| --------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ctx.image(assetId, { fit })`                 | An `<img class="mo-media">` for a staged still image in the variant of the current aspect (`16x9`, `9x16`, `1x1`, else the first available). `fit` is `"cover"` (default) or `"contain"`. Role `background` adds `.mo-media-fill` (full bleed, behind the content). The builder appends the element. |
| `ctx.sequence(assetId, { start, loop, fit })` | An `<img class="mo-media">` that plays a stock clip as a pre-extracted frame sequence. `start` is seconds from the scene start (default 0). Before it the first frame shows; after the last frame the last frame holds unless `loop` is true.                                                        |

```js
build(ctx) {
  ctx.root.prepend(ctx.image("0199eb00-0000-7000-8000-0000000000b1"));
  const clip = ctx.sequence("0199eb00-0000-7000-8000-0000000000b2", { start: 0.2, loop: true });
  ctx.root.querySelector(".frame").append(clip);
}
```

Asset IDs are string literals from the scene generator's list of available assets (ID, role, alt text, aspect variants). The static checks report `asset_reference` for a computed ID and `asset_unknown` for an ID outside the list. At run time an unknown ID returns a hidden placeholder and is listed in `window.__composition.media.unknown`, which the validator reports as `asset_unknown`. Images load only through these calls: a `/assets/` URL in markup or CSS fails the sanitizer with `forbidden_url`, and `<video>` stays forbidden.

Sequence timing is deterministic. At composition time `t` (ms), a sequence that starts at `startMs` with `fps` and `frameCount` shows:

```
local = t - startMs
index = local <= 0 ? 0 : floor(local * fps / 1000 + 1e-6)
index = loop ? index % frameCount : min(index, frameCount - 1)
```

The runtime exposes this as `Motionile.frameIndex`; it is parity-tested against `engine/media/frames.py` `frame_index` with the shared fixture `tests/fixtures/media/frame-index-parity.json`. `window.__mo_seekMedia(t)` sets each visible sequence to its frame and resolves when every changed frame is decoded. The sandbox's seek awaits it before the clock advances and the screenshot is taken, so capture, validation samples and the determinism check see the same frame for the same `t`.

### 5a.4 Brand templates and watermark

`Motionile.templates.logoReveal(ctx, { motion })` builds the logo-reveal intro: the logo centred, entering with `fade`, `scale` or `slide` (from `brand.intro.motion`) within at most 0.8 s. `Motionile.templates.endCard(ctx)` builds the end card: logo, call to action (`.mo-title`), handle, URL without the scheme, and the credits line when `showCredits` is on (at most six credits). Both set text only with `textContent`. The composer adds them as the reserved scenes `brand-intro` (first) and `brand-outro` (last) when the brand enables them; storyboard and narration scenes may not use those IDs. They are silent scenes of `intro.durationMs` and `endCard.durationMs` that the voicing stage inserts, and they count toward the 120-second narration limit.

When `watermark.enabled`, the runtime adds the logo as an `img.mo-watermark` inside the safe area at the chosen corner, `scalePercent` of the shorter stage side high (at most 30 % of the width) at `opacityPercent`, hidden while a brand scene is on screen. The logo must be a raster brand asset (PNG or WebP); SVG logos are rasterized before they reach a render. `window.__composition` gains `runtime: "1.1"` and `media: { unknown, sequences }`.

## 5b. `runtime@1.2`

`runtime@1.2` is served at `https://runtime.motionile.local/v1.2/` from `engine/render/runtime/v1_2`. It keeps every `runtime@1.1` member (brand tokens, fonts, `ctx.image`, `ctx.sequence`, templates, watermark) and adds the library registry, time adapters, loop traps, runtime components and curated runtime assets ([ADR 0076](adr/0076-runtime-library-registry.md) to [ADR 0080](adr/0080-curated-runtime-assets-only.md)). `runtime@1` and `runtime@1.1` are unchanged byte for byte, and so are their goldens.

The composer writes `/v1.2/` for the whole document when any scene is a `scene-module@2`; a `scene-module@1` inside such a document is GSAP only. Otherwise the choice of section 5a applies. Render options accept `runtimeVersion` `"1"`, `"1.1"` or `"1.2"`; brand tokens and scene assets need `1.1` or `1.2`, and a composition that loads `/v1.2/` with other options fails in `preparing` with `unsupported_composition`. The generation pipeline asks the model for `scene-module@2` only while the platform setting `render.runtime_1_2_enabled` is on (default on in `local` and `ci`, off elsewhere until the owner switches it on).

### 5b.1 Bundle and registry

| Path                                               | Contents                                                                                                                                                      |
| -------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `base.css`                                         | The `runtime@1.1` stylesheet plus `.mo-canvas`, `.mo-lottie`, `.mo-component`, `.mo-math`, the component classes and the code token classes `mo-tok-<family>` |
| `motionile.js`                                     | The `window.Motionile` API of `runtime@1.1` plus the traps, adapters, helpers and component mounting below; `Motionile.runtime` is `"1.2"`                    |
| `components/<group>.js`, `components/catalog.json` | The runtime components ([`render-components.md`](render-components.md)); the schemas under `components/schemas/` are read by the server and not served        |
| `fonts/fonts.css` and the brand fonts              | The `runtime@1.1` font files, served from the same bytes                                                                                                      |
| `libraries/<name>@<version>/<path>`                | The registry files ([`render-libraries.md`](render-libraries.md))                                                                                             |
| `libraries/index.json`                             | The public registry index: name, version, licence, globals, exposed globals, adapter, capabilities, weight, banned APIs and files with SHA-384, in load order |

`runtime@1.2` serves no `gsap/` path: GSAP loads only through the `gsap@3.15.0` registry entry, and no GSAP plugin is available. `v1_2/manifest.json` lists every authored file with its SHA-256 and pins every library manifest by SHA-256 (`libraries`); `components` lists the bundled third-party packages for [`security/licenses.md`](security/licenses.md). `python -m motionile.engine.render.runtime` rewrites the three runtime manifests, the registry schema and the index; unit tests fail when a committed file differs from a fresh build.

### 5b.2 Load order

The composer writes the head in this order: `base.css`; library stylesheets; the token style (unbranded jobs); one style per scene; `motionile.js`; library scripts in `loadOrder`, GSAP always included; the component group scripts the composition uses (and `components/layout.js` whenever a `brand-outro` scene exists); then the inline `Motionile.composition`. Library tags carry `integrity` and `crossorigin="anonymous"`; component scripts are runtime files pinned by the `runtime@1.2` manifest.

```html
<link rel="stylesheet" href="https://runtime.motionile.local/v1.2/base.css" />
<script src="https://runtime.motionile.local/v1.2/motionile.js"></script>
<script
  src="https://runtime.motionile.local/v1.2/libraries/gsap@3.15.0/gsap.min.js"
  integrity="sha384-XmJ9SoHtVOHoQUcKvFAzVXwdkKo1Ie3bhmSoIAkcdsHGaIrVJIkmozyq0FJeb/Ly"
  crossorigin="anonymous"
></script>
<script
  src="https://runtime.motionile.local/v1.2/libraries/d3@1.0.0/d3.min.js"
  integrity="sha384-dYRBoeV8EwuY+qc4u9n8BvjCfJea6L8Jr0xxRL/SK007JJE7i/655rZPLVNnorG/"
  crossorigin="anonymous"
></script>
<script src="https://runtime.motionile.local/v1.2/components/data.js"></script>
```

`motionile.js` must precede every library script: if a library global already exists when it loads, `Motionile.composition` throws `Load motionile.js before the library scripts: <names>`.

### 5b.3 Scene declarations

Each entry of `Motionile.composition({ aspects, scenes })` may add:

- `libraries`: at most 10 unique registry names (`gsap`, `three`, `lottie`, `anime`, `pixi`, `d3`, `katex`, `rough`, `noise`, `canvas2d`). An unknown name throws `library_unknown: …`; a declared library whose script is not loaded throws `library_missing: …`.
- `components`: at most 6 entries `{ id, name, props }`, `id` matching `^[a-z][a-z0-9-]{0,31}$` and unique, `name` a registered component; props are structured-cloned and deep-frozen. An unregistered name throws `component_unknown: …`.

The composer writes both from the scene module. A thrown build fails the render with `page_error` and the message in the report.

### 5b.4 Traps and the clock

`motionile.js` installs these traps as it loads, before any library script ([ADR 0077](adr/0077-one-master-clock-and-loop-traps.md)):

- `requestAnimationFrame`, `setTimeout`, `setInterval` and `requestIdleCallback` become non-writable stubs that return an ID and never fire; `cancelAnimationFrame`, `clearTimeout`, `clearInterval` and `cancelIdleCallback` become no-ops; `queueMicrotask` is unchanged.
- A call before `Motionile.composition` runs counts as `load`, a call inside a runtime-owned library call (for example `lottie.loadAnimation`) counts as `library`, and any other call is a loop violation `{ api, phase: "build" | "seek" | "idle", scene, adapter }` (at most 20 are kept). Any violation fails the render with `nondeterministic_loop`.
- `Date` (no-argument constructor, `Date()`, `Date.now`) returns `1700000001000 + t` and `performance.now()` returns `t`, where `t` is the composition time of the last seek (0 during the build).
- A trap that cannot be installed makes `Motionile.composition` throw.

`sandbox_init.js` keeps its own native `requestAnimationFrame`, so the settle frames still run. For every runtime version it also redefines `OffscreenCanvas` and `HTMLCanvasElement.prototype.transferControlToOffscreen` as non-configurable `undefined`: three.js and PixiJS feature-detect them inside `try`, and `new OffscreenCanvas()` in a scene throws a `TypeError` (`page_error`).

### 5b.5 Adapters and the per-frame sequence

`Motionile.adapt(name, instance, { seek(tSceneMs), ready() })` registers an adapter on the scene being built; it throws outside a build, `name` matches `^[a-z][A-Za-z0-9-]{0,39}$`, and it returns `instance`. The `ctx` helpers below create the adapters for each library.

On every frame the sandbox:

1. seeks `window.__timeline` to `t`;
2. pauses every `document.getAnimations()` animation at `t` and seeks SVG SMIL;
3. calls `window.__mo_seekAdapters(t)`: each adapter is seeked to `clamp(t - scene.startMs, 0, scene.durationMs)`, inactive scenes included, an adapter whose local time equals its last seeked time is skipped, and every `ready()` is awaited;
4. awaits `window.__mo_seekMedia(t)`;
5. advances the frozen clock, waits two animation frames and takes the screenshot.

The seek resolves to `{ violations, runtime: { loopViolations, heavy } }` on `runtime@1.2` pages, and the sandbox raises `nondeterministic_loop` or `scene_too_heavy` from it. On `runtime@1` and `runtime@1.1` pages `__mo_seekAdapters` is undefined and the seek resolves to the violation count as before. A loop scheduled during the settle frames is caught at the next seek.

### 5b.6 Scene context additions

| Member                                       | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| -------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ctx.libraries`                              | The frozen list of declared library names                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `ctx.library(name)`                          | The global of a declared, exposed library (`gsap`, `three`, `anime`, `pixi`, `d3`, `katex`, `rough`); `gsap` is always allowed. An undeclared library throws `library_undeclared: …`                                                                                                                                                                                                                                                                      |
| `ctx.three(options, update)`                 | A stage-sized WebGL canvas with a renderer, scene and camera (options `fov` 45, `near` 0.1, `far` 1000, `position` `[0, 0, 5]`, `lookAt` `[0, 0, 0]`, `orthographic`, `layer` `back` or `front`). Returns `{ THREE, renderer, scene, camera, canvas, width, height, gltf(slug, { animation, loop }), texture(slug, { colorSpace }), mediaTexture(assetId), mixer(root), postprocessing() }`. `update(tSceneMs, api)` sets every transform from time alone |
| `ctx.pixi(setup, update, options)`           | A PixiJS application on a stage-sized canvas, ticker stopped; returns `{ app, canvas }`. `update(tSceneMs, app)` runs on each seek before `app.render()`                                                                                                                                                                                                                                                                                                  |
| `ctx.canvas(draw, options)`                  | A stage-sized Canvas 2D canvas; each seek clears it and calls `draw(context, tSceneMs, { width, height, random, noise })`                                                                                                                                                                                                                                                                                                                                 |
| `ctx.lottie(slug, { segment, speed, loop })` | A `div.mo-lottie` playing a curated Lottie asset, seeked frame by frame (`speed` at most 10); the builder places it                                                                                                                                                                                                                                                                                                                                       |
| `ctx.anime(factory)`                         | The paused timeline that `factory(anime)` returns, seeked in milliseconds                                                                                                                                                                                                                                                                                                                                                                                 |
| `ctx.katex(tex, { displayMode })`            | A `.mo-math` element with the typeset formula (at most 4,000 characters), rendered once                                                                                                                                                                                                                                                                                                                                                                   |
| `ctx.rough(svg, seed)`                       | A Rough.js SVG generator with a non-zero seed derived from the composition seed                                                                                                                                                                                                                                                                                                                                                                           |
| `ctx.random(seed)`                           | A mulberry32 generator seeded from the composition seed and `seed` (a finite number or a string of at most 64 characters)                                                                                                                                                                                                                                                                                                                                 |
| `ctx.noise(seed)`                            | `{ noise2D, noise3D }` from simplex-noise with an alea generator seeded the same way; needs `noise` declared                                                                                                                                                                                                                                                                                                                                              |
| `ctx.use(componentId)`                       | Mounts a declared component into a new `div.mo-component` on the safe area and returns `{ id, name, element, timeline }`; the component's timeline joins the scene timeline at zero; mounting twice throws                                                                                                                                                                                                                                                |

Each helper works only while its scene builds and needs its library declared (`ctx.three` → `three`, `ctx.pixi` → `pixi`, `ctx.canvas` → `canvas2d`, `ctx.lottie` → `lottie`, `ctx.anime` → `anime`, `ctx.katex` → `katex`, `ctx.rough` → `rough`, `ctx.noise` → `noise`). Canvases are `canvas.mo-canvas[data-mo-adapter][data-mo-layer]`, prepended to the scene root at `z-index: -1` (`back`) or `1` (`front`). Every asset load is a readiness promise awaited before `__ready` resolves. A missing curated or scene asset renders nothing and is listed in `window.__composition.media.unknown`, which the validator reports as `asset_unknown`. Per-library behaviour (loop switches, seek calls, limits) is in [`render-libraries.md`](render-libraries.md).

### 5b.7 Components

`Motionile.components` holds the 32 runtime components; group scripts register into it at load and `Motionile.composition` freezes it. `Motionile.templates.endCard` mounts the `endCard` component and throws `component_unknown` when `layout.js` is not loaded. Props, examples and weights are in [`render-components.md`](render-components.md); `codeBlock` receives its `highlighted` tokens from the composer (Pygments 2.21.0).

### 5b.8 Curated runtime assets

Lottie animations, GLB models, textures and environment maps come only from the curated `runtime_assets` table ([ADR 0080](adr/0080-curated-runtime-assets-only.md)), referenced by slug (`^[a-z0-9]+(-[a-z0-9]+)*$`, at most 64 characters). At the start of `capturing` the media pipeline stages every enabled slug that a `runtime@1.2` composition names as a quoted string literal (`"…"`, `'…'` or a template literal without substitutions), through the `media.runtime_asset_sources` port that `runtime_assets` registers. Runtime 1 and 1.1 compositions stage nothing. The total is at most `RENDER_MAX_RUNTIME_ASSET_BYTES` (`runtime_assets_too_large`), and each body must match its recorded size and SHA-256 (`runtime_asset_integrity`). The sandbox injects the payloads before any page script as `window.__runtimeAssets`: `{ "<slug>": { kind: "lottie", contentType, text } }` or `{ kind: "gltf" | "texture" | "environment", contentType, base64 }`. Nothing is fetched. Composition checks on the `render` queue stage the same way.

### 5b.9 Software WebGL

Compositions that load a library with the `webgl` capability (`three`, `pixi`) render in a second Chromium launched on first need with the same process marker and three extra switches:

```
--use-angle=swiftshader --use-gl=angle --enable-unsafe-swiftshader
```

ANGLE on SwiftShader ("SwANGLE") provides WebGL 2 on hosts without a GPU. Since M139 Chromium no longer falls back to SwiftShader on its own, and it documents the opt-in as not intended for untrusted content; the compensating controls are in [`security/threat-model.md`](security/threat-model.md) row R-10. Every other composition starts with exactly the `runtime@1` switches. `chromium_sandbox=True` is always passed, so Playwright never adds `--no-sandbox`; `--disable-gpu-sandbox`, `--in-process-gpu` and `--ignore-gpu-blocklist` are never used, and a unit test checks all of this. The WebGL browser is probed once (`render.webgl_probe` log event with `available` and the renderer string); without WebGL 2 the render fails with `webgl_unavailable`.

WebGL compositions capture with at most `min(RENDER_PARALLEL_PAGES, RENDER_WEBGL_PARALLEL_PAGES, MemAvailable / RENDER_WEBGL_PAGE_MEMORY_MB)` pages (at least one; the memory term applies where `/proc/meminfo` exists). A frame or step that exceeds `RENDER_FRAME_TIMEOUT_SECONDS` on a WebGL page fails with `shader_timeout` instead of `timeout`.

### 5b.10 Resource limits

The sandbox injects `window.__limits` (`maxDrawCalls`, `maxTriangles`, `maxTextureBytes`, `maxPixiObjects`) from `RENDER_MAX_DRAW_CALLS`, `RENDER_MAX_TRIANGLES`, `RENDER_MAX_TEXTURE_BYTES` and `RENDER_MAX_PIXI_OBJECTS`. After each seek, three.js scenes compare draw calls, triangles and estimated texture bytes, and PixiJS scenes their object count and texture bytes. The first breach is recorded as `heavy: { scene, metric, value, limit }` and fails the render with `scene_too_heavy`.

### 5b.11 `window.__composition`

`runtime@1.2` adds `libraries` (the sorted union of declared names), `adapters` (`{ scene, name, kind, canvas }`), `components` (`{ scene, id, name }`) and the live fields `loopViolations`, `heavy` and `trapped` (`{ load, library }` counts) to the `runtime@1.1` fields; `runtime` is `"1.2"`.

### 5b.12 `scene-module@2` and budgets

A `scene-module@2` (`engine/ai/scenes/models.py`, `SceneModuleV2`) has the `scene-module@1` fields plus `libraries` (unique registry names) and `components` (at most 6 `{ id, name, props }`, props at most 20,000 characters, counted toward the 120,000-character module limit). `scene-module@1` stays valid and is GSAP only. The static checks add: globals limited to the exposed globals of declared libraries (`library_undeclared`), banned APIs (`library_banned_api`), seeds for Rough.js (`library_seed_required`), component names, libraries and props (`component_unknown`, `library_undeclared`, `component_props_invalid`), curated slugs in `ctx.lottie`, `three.gltf` and `three.texture` literals (`asset_unknown`, `asset_reference`) and the budgets (`library_unknown`, `library_budget_exceeded`). Details are in [`ai-pipeline.md`](ai-pipeline.md) section 3.2.

| Budget                        | Setting                                                                                 | Default | Code                                     |
| ----------------------------- | --------------------------------------------------------------------------------------- | ------- | ---------------------------------------- |
| Libraries per scene (no GSAP) | `min(render.max_libraries_per_scene, RENDER_MAX_LIBRARIES_PER_SCENE)`                   | 3       | `library_budget_exceeded` (`libraries`)  |
| Components per scene          | fixed                                                                                   | 6       | `library_budget_exceeded` (`components`) |
| Job weight                    | `render.max_job_weight`                                                                 | 60      | `library_budget_exceeded` (`weight`)     |
| Library bytes per composition | `RENDER_MAX_LIBRARY_BYTES`; every file of the loaded non-GSAP libraries, fonts included | 6 MiB   | `library_budget_exceeded` (`bytes`)      |

A scene weighs 1 when it is `scene-module@1`, and otherwise `max(1, weight of GSAP and its declared libraries + weights of its components)`; the job weight is the sum over scenes, and job-level findings are attributed to the heaviest `scene-module@2` scene. The weights per library are in [`render-libraries.md`](render-libraries.md) section 1. The generation pipeline scales the render wait by `clamp(ceil(job weight / scenes), 1, 4)`.

## 6. Determinism

The same composition, audio and options give frame-identical output ([ADR 0024](adr/0024-deterministic-capture-through-web-animations-and-frozen-clock.md)).

For each frame at time `t`:

1. Seek `window.__timeline` to `t`.
2. Pause every animation from `document.getAnimations()` and set its `currentTime` to `t` (CSS animations, CSS transitions, Web Animations API).
3. Advance the frozen clock by one frame.
4. Wait for two animation frames.
5. Take the screenshot.

Time is frozen with Playwright's clock (`Date`, `performance.now`, timers, `requestAnimationFrame`) and `Math.random` is a seeded generator installed before any page script. In `runtime@1.1` the seek in step 1 also awaits `window.__mo_seekMedia(t)`, so frame sequences show the frame for `t` before the screenshot. In `runtime@1.2` it first awaits `window.__mo_seekAdapters(t)`, which seeks every library adapter and waits for its readiness, and timers, `requestAnimationFrame`, `Date` and `performance.now` are trapped by the runtime (section 5b.4). Screenshots never use `animations: "disabled"`. Frames are streamed to ffmpeg's standard input and never written to disk.

Parallel capture splits the timeline into contiguous chunks of `RENDER_CHUNK_SECONDS` seconds each, captured by `RENDER_PARALLEL_PAGES` pages. Chunk boundaries do not depend on the number of pages, so the same frames come out of one page or many. Each chunk is encoded as its own segment that starts on a keyframe, and segments are joined with ffmpeg's concat demuxer without re-encoding. Segments are encoded without B-frames and with a closed GOP, so each starts at time zero and the join is exact; the encoder thread count is pinned so the bitstream does not depend on the machine.

**Known limit (Phase 13.5 finding).** Chromium re-rasters only the invalidated part of a tile, and when that part cuts through an anti-aliased curved or diagonal edge the pixels can differ by 1 to 7 levels from a full raster, depending on the frame captured before. A fresh page's first frame is a full raster, so a frame at the start of a chunk on one page can differ slightly from the same frame captured in sequence on another, for every runtime version. The same page seeking in any order gives identical frames, and the difference is invisible after H.264, but two renders with `RENDER_PARALLEL_PAGES` above 1 are not guaranteed byte-identical frames. Appending `--disable-partial-raster` removed most of the differences when it was tried; it changes the launch arguments of every composition and is an open owner decision ([ADR 0077](adr/0077-one-master-clock-and-loop-traps.md)). The runtime components avoid the pattern ([`render-components.md`](render-components.md)).

## 7. Static checks: the sanitizer

`engine/render/sanitize.py` parses the document with a spec-compliant HTML5 parser, then rejects or strips the constructs below and returns the cleaned document plus findings. Findings have `code`, `severity` (`error` or `warning`), `message`, `selector` and `detail`. Any error finding fails the render with `invalid_composition` after the report is stored.

| Code                    | Severity | Rule                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ----------------------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `forbidden_element`     | error    | `iframe`, `frame`, `frameset`, `object`, `embed`, `form`, `base`, `meta` with `http-equiv`, `link` other than runtime stylesheets, `audio`, `video`, `portal`, `applet`, `noscript`, `noembed`, `noframes`, `xmp`, `plaintext`, `script` with a type other than JavaScript or module                                                                                                                                                                                                                                                                                                                                                                                                          |
| `forbidden_attribute`   | error    | Event-handler attributes (`on*`), `srcdoc`, `formaction`, `ping`, `target` on links, SVG `animate` and `set` elements that target `href` or an event handler                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `forbidden_url`         | error    | A document that loads runtime scripts or stylesheets from more than one runtime version; `javascript:` URLs, staged asset URLs (`/assets/`) and any URL outside the runtime origin and `data:` images in `src`, `href`, `xlink:href`, `srcset`, `poster`, `action`, CSS `url()`, `image-set()` and `@import` (in `<style>` and `style=""`). A `var()`, `attr()` or `env()` anywhere inside `url()`, `src()`, `image()`, `image-set()` or `cross-fade()` is rejected because its value cannot be checked, and so is a string in a custom property that starts with a URL scheme (`http:`, `https:`, `ftp:`, `file:`, `javascript:`, `ws:`, `blob:`, `data:` that is not a valid image) or `//` |
| `html_too_large`        | error    | More than 1 MB of markup, not counting `data:` URIs (the whole document may not exceed 3 MB)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `data_uris_too_large`   | error    | More than 2 MB of `data:` URIs in total                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `too_many_elements`     | error    | More than 5,000 elements                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `invalid_data_uri`      | error    | A `data:` URI that is not an image or font, or is not valid base64                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `script_api`            | warning  | The script screen found `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `sendBeacon`, `eval`, `Function`, `import()`, `importScripts`, `Worker`, `SharedWorker`, `serviceWorker`, storage, cookie, `window.open`, `location` or `history` use, `RTCPeerConnection` or computed access to `window` or `globalThis`. It is defense in depth only; the sandbox is the real control                                                                                                                                                                                                                                                                                                        |
| `scene_mismatch`        | error    | With the narration's scene IDs given: the `[data-scene]` elements are extra, duplicated or out of order                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `scene_element_missing` | error    | With the narration's scene IDs given: a scene has no `[data-scene]` element                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `composition_multiple`  | error    | More than one `Motionile.composition` call in the scripts                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `library_unknown`       | error    | A `<script src>` or `<link href>` under `/v1.2/libraries/` that is not a registry file (`runtime@1.2`); the element is stripped                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `library_integrity`     | error    | A registry library tag whose `integrity` is missing, uses another algorithm or differs from the registry SHA-384 (`runtime@1.2`); the element is stripped                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `parse_error`           | warning  | The parser recovered from malformed markup; the cleaned document is what the browser would build                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

When a document loads the Lottie library, a `class` attribute containing `lottie` or `bodymovin` is `forbidden_attribute` and removed, because the player auto-registers such elements. A document that loads a `/v1.2/` library beside a script or stylesheet of another runtime version is `forbidden_url`. `SanitizeResult` records the library names a document loads and whether any needs WebGL, which selects the browser of section 5b.9. Library files loaded by `src` are vendor code pinned by integrity and are not screened.

Stripped elements and attributes are removed from the cleaned document and reported, so the repaired generator can see what happened. `script_api` findings are warnings so a false positive never blocks a render by itself; a real attempt still fails in the sandbox.

## 8. The sandbox

`engine/render/sandbox.py` ([ADR 0026](adr/0026-render-sandbox-design.md)).

- **Browser:** Playwright Chromium with its sandbox enabled; `--no-sandbox` is never passed. The worker container runs as a non-root user with Playwright's recommended seccomp profile.
- **Process:** Chromium starts with an explicit environment and nothing else: `PATH`, `HOME` (the work directory when configured), `SYSTEMROOT`, `TEMP`, `TMP` and `TMPDIR` as the process has them, plus `LANG=C.UTF-8` and `TZ=UTC`. The engine reads no environment itself; `modules/media` builds `RenderEngineConfig.browser_environment` from `Settings.process_environment`, so a worker secret (database, provider or signing keys) never reaches the browser process. When the browser or the Playwright driver does not stop within `shutdown_timeout_seconds`, the sandbox lists the processes whose command line carries its own `--motionile-render-id=<marker>`, adds their descendants and kills them, children first; it never touches a process without the marker.
- **Context:** a fresh browser context per render and per aspect; no permissions; downloads, service workers, WebRTC, geolocation and notifications disabled; JavaScript enabled; `deviceScaleFactor` 1.
- **Document:** the renderer fulfills the composition at `https://runtime.motionile.local/composition.html` with a strict `Content-Security-Policy` header (`default-src 'none'`, `script-src` and `style-src` from the runtime origin plus `'unsafe-inline'`, `img-src` and `font-src` from `data:` and the runtime origin, `connect-src 'none'`, `frame-src 'none'`, `worker-src 'none'`, `media-src 'none'`, `object-src 'none'`, `form-action 'none'`, `base-uri 'none'`, `sandbox allow-scripts`) and a restrictive `Permissions-Policy`.
- **Network:** every request is intercepted. Only the runtime origin and `data:` are fulfilled, from local files; everything else is aborted and recorded. Staged scene media is served at `https://runtime.motionile.local/assets/<renderId>/<assetId>/<variant>` from files the pipeline staged in the render's work directory (`RenderMedia` in `engine/render/media.py`): `<variant>` is `16x9`, `9x16`, `1x1` or `original` for images and `frame-<n>` for one frame of a sequence, cut from the stored RIFF-concatenated WebP stream. Only canonical lowercase UUIDs, exactly three segments and no query or fragment are accepted. Another render's ID, an unstaged asset or variant, or a frame outside the sequence answers `404` and records a violation, so the render fails with `network_violation`. A CSP violation report counts as an attempt too. Any attempt fails the render with `network_violation`. Chromium also runs with a host resolver rule that fails every name and a black-hole proxy.
- **Violations:** besides aborted requests and CSP reports, a violation is any use of a blocked API (`fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, workers, WebRTC, storage, `navigator.sendBeacon`, `window.open`), any navigation, reload, popup, worker or download, and any browser message that says the sandbox or a policy blocked something. Service workers are off because the sandboxed document has an opaque origin, `worker-src` is `'none'` and the init script stubs `navigator.serviceWorker`; Playwright's `service_workers="block"` context option is not set because its injected script then throws under the CSP `sandbox` header and every render fails with `page_error`. A preflight is answered only for the exact runtime origin (scheme, host and port), so a look-alike host such as `runtime.motionile.local.evil.example` is a violation.
- **WebGL:** compositions that load `three` or `pixi` run in a second browser with software WebGL (section 5b.9); the sandbox, the context per render, the network rules and the timeouts are the same. A request for an unknown path under `/v1.2/libraries/` answers 404 and records the violation `library_unknown`, so the render fails with `network_violation`.
- **Limits:** timeouts on page load, `__ready` and every per-frame evaluation; a hung page is killed and the render fails with `timeout`. `pageerror` events and console errors fail the render with `page_error` and the messages in the report. A browser crash fails with `browser_crash`. A runaway allocation ends either in a crash (heap limit) or in `timeout` (the page is killed when its evaluation exceeds the limit); the container's memory limit is the backstop.

| Error code              | Cause                                                                                                                          |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `network_violation`     | Any request to anything but the runtime origin or `data:`, including CSP hits                                                  |
| `timeout`               | Page load, `__ready`, a frame or a stage exceeded its limit                                                                    |
| `page_error`            | An uncaught exception, a rejected `__ready` or a console error                                                                 |
| `browser_crash`         | The browser process or the page crashed or ran out of memory                                                                   |
| `nondeterministic_loop` | A timer, animation frame or idle callback was requested after the composition started (`runtime@1.2`, section 5b.4)            |
| `scene_too_heavy`       | A three.js or PixiJS scene exceeded a draw-call, triangle, texture or object limit after a seek (`runtime@1.2`, section 5b.10) |
| `webgl_unavailable`     | The composition needs WebGL 2 and the WebGL browser of the worker cannot create a context (section 5b.9)                       |
| `shader_timeout`        | A frame or step on a WebGL page exceeded `RENDER_FRAME_TIMEOUT_SECONDS`, for example a shader that never finishes compiling    |

## 9. Validation

`engine/render/validate.py` produces a `ValidationReport`:

```json
{
  "version": 1,
  "valid": false,
  "issues": [
    {
      "code": "font_too_small",
      "severity": "error",
      "kind": "layout",
      "message": "Text is 24px; the minimum for 9:16 is 34px",
      "scene": "intro",
      "timeMs": 1800,
      "aspect": "9:16",
      "selector": "#footnote",
      "detail": { "fontSizePx": 24, "minimumPx": 34 }
    }
  ],
  "stats": { "scenes": 3, "aspects": 3, "samples": 27, "durationMs": 7210 }
}
```

`valid` is false when any issue has severity `error`. Errors block the render with `validation_failed`; warnings are reported. `kind` is `sanitize`, `contract`, `layout` or `runtime`. Phase 9 adds the vision-model review and automatic repair on top of this report. The generation pipeline runs the same sanitizer, sandbox and validator through the task `media.check_composition` on the `render` queue (ADR 0035): the submitter writes the composition and narration to `work/jobs/<jobId>/checks/<checkId>/request.json`, where `checkId` is the SHA-256 of the composition, the narration, the aspects and the mode, and polls for `result.json`, which holds this report and, when frames were wanted, a manifest of PNG frames sampled at 25 % and 75 % of every scene in every aspect and downscaled to at most 768 pixels wide.

### 9.1 Contract checks

| Code                      | Severity | Rule                                                                                                                                                                                                                             |
| ------------------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `composition_missing`     | error    | `window.__timeline` or `window.__composition` does not exist once `__ready` resolved                                                                                                                                             |
| `scene_mismatch`          | error    | The composition's scene IDs differ from the narration's, in content or order                                                                                                                                                     |
| `scene_element_missing`   | error    | A scene has no `[data-scene]` element                                                                                                                                                                                            |
| `aspect_unsupported`      | error    | A requested aspect is not in the composition's `aspects`                                                                                                                                                                         |
| `duration_mismatch`       | error    | The timeline duration differs from the narration duration by more than 50 ms                                                                                                                                                     |
| `scene_boundary_mismatch` | error    | A scene's start or end differs from the narration by more than 50 ms                                                                                                                                                             |
| `scene_overflow`          | error    | A scene's animations end after the scene's end by more than 50 ms                                                                                                                                                                |
| `asset_unknown`           | error    | `ctx.image`, `ctx.sequence` or a curated asset helper (`ctx.lottie`, `three.gltf`, `three.texture`, a component asset prop) asked for an asset the render does not provide (`runtime@1.1`, `runtime@1.2`)                        |
| `non_deterministic_state` | error    | Two samples at the same time, taken in a different order, produce different pixels                                                                                                                                               |
| `library_undeclared`      | error    | Defined in the catalog for a library used without being declared; today the static checks report it, and at run time a helper for an undeclared library throws `library_undeclared: …`, which reaches the report as `page_error` |

### 9.2 Sampled-frame layout checks

Samples are taken at the start, middle and end of every scene, per aspect (50 ms after the start and 50 ms before the end, so a scene's own state is visible). A second probe one frame later finds elements that are still animating; those are skipped at that sample, so checks judge settled states. Text boxes are measured per line box (line height, not glyph extents). Contrast takes the 1st percentile of a pixel grid behind each text box, with text hidden.

| Code                        | Severity | Rule                                                                                                                                                                                                    |
| --------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `text_overflow`             | error    | Visible text overflows its own element box by more than 2 px                                                                                                                                            |
| `safe_area_violation`       | error    | Visible text extends outside the safe area of the aspect                                                                                                                                                |
| `text_overlap`              | error    | Two visible text boxes that are not nested intersect by more than 16 px²                                                                                                                                |
| `font_too_small`            | error    | A visible text element's font size is below `--mo-text-small` for the aspect                                                                                                                            |
| `contrast_low`              | error    | Text contrast is below WCAG AA (4.5:1, or 3:1 for text of at least 24 px, or 18.66 px bold), computed from rendered colors: the text color with its opacity against the pixels rendered behind the text |
| `element_offscreen`         | error    | An important element (visible text, or any element with `data-important`) lies outside the viewport                                                                                                     |
| `empty_scene`               | warning  | The middle sample of a scene shows no visible content                                                                                                                                                   |
| `media_safe_area_violation` | error    | A settled, visible scene image or sequence (`img[data-mo-asset]`) whose role is not `background` extends outside the safe area of the aspect (`runtime@1.1`)                                            |
| `canvas_blank`              | error    | A scene's adapter canvases stay blank (every channel spread at most 4) at all three samples (`runtime@1.2`, section 9.3)                                                                                |
| `canvas_static`             | warning  | The canvas crops at the start, middle and end samples are identical and no canvas is inside an element marked `data-mo-static` (`runtime@1.2`)                                                          |
| `canvas_contrast_low`       | error    | `contrast_low` for text whose box overlaps an adapter canvas, measured on the canvas pixels behind it (`runtime@1.2`)                                                                                   |

### 9.3 Canvas and WebGL scenes

DOM layout checks cannot see inside a canvas, so scenes with an adapter canvas (`canvas[data-mo-adapter]`, created by `ctx.three`, `ctx.pixi` and `ctx.canvas`) get extra checks. `runtime@1` and `runtime@1.1` pages have no such canvases and are validated exactly as before.

- **Blank frames.** At each sample the validator hides every other element, takes a canvas-only screenshot and crops it to the union of the canvas rectangles; when every colour channel varies by at most 4 levels at all three samples, the scene is `canvas_blank`.
- **Motion.** Identical start, middle and end crops give `canvas_static`, unless a canvas sits inside an element with `data-mo-static` (a component that is meant to stand still).
- **Contrast.** Text over a canvas is measured against the canvas pixels under its box and reported as `canvas_contrast_low`.
- **Vision review.** The generation pipeline always runs the vision-model review of key frames for scenes whose libraries draw on a canvas (`three`, `pixi`, `canvas2d`), even when `ai.visual_review_enabled` is off ([`ai-pipeline.md`](ai-pipeline.md) section 19.5).

## 10. The pipeline

`render.run` is a procrastinate task on the `render` queue. `modules/media` orchestrates; `engine/render` and `engine/audio` do the work.

| Stage        | Status       | Work                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Checkpoint outputs under `work/renders/<id>/`    |
| ------------ | ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| `preparing`  | `preparing`  | Fetch the composition, sanitize it, check that its `[data-scene]` elements match the narration scenes of the options, store the cleaned document With brand tokens the narration scenes include `brand-intro` and `brand-outro` when enabled; brand or media options with a composition that is not `runtime@1.1` fail with `unsupported_composition`.                                                                                                                                                                                          | `composition.clean.html`, `report.sanitize.json` |
| `voicing`    | `voicing`    | Synthesize each scene through `tts_cache` or probe uploaded audio, normalize to 48 kHz, assemble `window.__narration` Narration uses the brand pronunciation plan; silent brand scenes are written as WAV; the checkpoint records `brandMs`, the brand scene time that is excluded from charged seconds, and `sourcesCardMs`, the sources card time (with its padding unless it closes the video) that custom renders do not charge.                                                                                                            | `scene-<n>.wav`, `narration.json`                |
| `mixing`     | `mixing`     | Concatenate, add music with ducking, two-pass loudness, encode AAC                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | `audio.m4a`                                      |
| `capturing`  | `capturing`  | Run the browser contract and layout validation against the real narration, then per aspect capture chunks in parallel into video-only segments First stages brand and scene media: owner-scoped asset lookups, ready raster assets only, frame counts checked; a missing or foreign asset fails with `unsupported_composition`. A `runtime@1.2` composition also gets the curated runtime assets it names (section 5b.8), loaded once and handed to validation and every aspect capture; they are not checkpointed and are reloaded on a retry. | `report.json`, `segments/<aspect>/<chunk>.mp4`   |
| `encoding`   | `encoding`   | Per aspect, join segments, mux audio, optional subtitle burn-in, `+faststart`, ffprobe verification Burn-in uses the brand caption style and the fonts of the composition's runtime version.                                                                                                                                                                                                                                                                                                                                                    | `video/<aspect>.mp4`                             |
| `finalizing` | `finalizing` | Thumbnails (WebP and JPEG), subtitles (WebVTT, SRT), upload to `media/`, create assets and renditions                                                                                                                                                                                                                                                                                                                                                                                                                                           | none; the renditions are the result              |

Contract and layout validation need the narration, so they run at the start of `capturing`, before any frame is captured; a failing validation ends the render before the expensive part. The sanitizer and the scene check run earlier, in `preparing`.

- **Checkpoints.** A stage writes its outputs under deterministic keys and records completion in `renders.checkpoints` (`completedAt`, `keys` and stage data such as `paddingMs` and `totalFrames`) in the same transaction that moves the status to the next stage; the mixed audio and the final renditions are stored as assets inside that transaction. A retry resumes at the first incomplete stage; within `capturing` it skips every segment object whose `plan` metadata (a fingerprint of frame rate, chunk length, frame count and encoder settings) matches, and reuses `report.json` instead of validating again; `encoding` skips every aspect whose `video/<aspect>.mp4` exists and downloads missing segments from storage on demand. Uploaded scene audio is kept at `work/renders/<id>/upload-<sceneId>.<ext>` and recorded in the `upload` checkpoint when the render is created.
- **Progress.** Each update writes `stage` and `progress` to the render (progress never decreases) and publishes a JSON message `{ "renderId", "status", "stage", "progress", "at" }` to the Redis channel built by `render_channel(keys, renderId)`, which is `<REDIS_KEY_PREFIX>:render:<id>`. A terminal message also carries `errorCode` and `errorMessage` when the render failed. A heartbeat touches `updated_at` every 30 seconds while a stage runs, so only a dead worker looks stalled. Progress weights: prepare 5, voicing 15, mixing 10, capturing 55, encoding 10, finalizing 5.
- **Cancellation.** `cancel_render` sets `cancel_requested_at` and a Redis flag (`<prefix>:render.cancel:<id>`); a queued render becomes `cancelled` at once. Capture checks the flag between frames and the database every five seconds, other stages between steps. A cancelled render ends `cancelled`; cancelling a finished render returns it unchanged.
- **Guardrails.** Per-stage timeouts, a free-disk check before capture (`RENDER_MIN_FREE_DISK_MB`), temporary directory cleanup even on failure, a maximum narration of 120 seconds plus a 1-second tail, and at most 3 aspects.
- **Failures.** Deterministic failures (`invalid_composition`, `validation_failed`, `network_violation`, `timeout`, `page_error`, `browser_crash`, `duration_limit_exceeded`, `insufficient_disk`, `tts_failed`, `output_check_failed`, `music_track_unavailable`, `unsupported_composition`, `provenance_failed` when finalizing cannot sign or verify the content credentials of a rendition or poster, and for `runtime@1.2` `nondeterministic_loop`, `scene_too_heavy`, `webgl_unavailable`, `shader_timeout`, `runtime_assets_too_large` and `runtime_asset_integrity`) end the render `failed`. Infrastructure failures re-raise so the task retries and resumes. `media.fail_stalled_renders` fails a render whose `updated_at` has not moved for `RENDER_STALL_SECONDS` with `render_stalled`.

### 10.1 Output

- Video: H.264 High profile, `yuv420p`, constant frame rate, BT.709 color tags (`colorspace`, `color_primaries`, `color_trc` = `bt709`, limited range), `+faststart`, CRF and preset from settings.
- Audio: AAC at 48 kHz, −16 LUFS integrated, −1.5 dBTP true peak.
- The video lasts the narration plus the tail (`RENDER_TAIL_MS`, default 1000 ms) of the final state; the audio is padded with silence to the same length and the music fades out over it.
- Thumbnail: a poster frame per aspect at `RENDER_POSTER_MS` (clamped to the duration), WebP and JPEG.
- Every output is probed with ffprobe: duration, frame count, resolution, codecs, pixel format, color tags, and audio and video durations within 100 ms of each other. A mismatch fails the render with `output_check_failed`.

## 11. Storage layout

Only `media/` is served by the CDN.

| Prefix                                                    | Contents                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| --------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `media/u/<userId>/renders/<renderId>/`                    | `16x9.mp4`, `9x16.mp4`, `1x1.mp4`; `poster-<aspect>.webp` and `.jpg`; `subtitles.vtt`, `subtitles.srt`; `audio.m4a`; `composition.html`                                                                                                                                                                                                                                                                                                         |
| `work/renders/<renderId>/`                                | Stage checkpoints and intermediate files; a bucket lifecycle rule expires them after 7 days                                                                                                                                                                                                                                                                                                                                                     |
| `work/jobs/<jobId>/checks/<checkId>/`                     | Composition checks of the generation pipeline: `request.json`, `result.json` and `frames/<n>.png` ([ADR 0035](adr/0035-composition-checks-run-on-the-render-queue.md)); the same 7-day lifecycle rule applies. Free scene previews (`validate_scenes`, [ADR 0051](adr/0051-bring-your-own-model-render-path.md)) use a per-user scope ID, the `uuid5` of the user ID, in place of the job ID                                                    |
| `media/u/<userId>/scene-media/<assetId>/`                 | `16x9.webp`, `9x16.webp`, `1x1.webp`: per-aspect variants of a scene image, served by the CDN like the rest of `media/`                                                                                                                                                                                                                                                                                                                         |
| `private/u/<userId>/scene-media/<assetId>/`               | `original.<ext>` (the provider's original bytes, kept as a C2PA ingredient) and `frames.webps` (a stock clip as RIFF-concatenated WebP frames at the render frame rate); private, never on the CDN, staged into the render work directory when a render uses them                                                                                                                                                                               |
| `work/brand-previews/u/<userId>/<profileId>/<previewId>/` | `brand-intro-<aspect>.png` and `brand-outro-<aspect>.png` with `16x9`, `9x16` or `1x1` (`brand_preview_still_key`): free brand preview stills rendered on the `render` queue below paid renders, after the same sanitizer, sandbox and browser validator as a render (`validation_failed` on validator errors); private, delivered only through presigned URLs, removed with the profile or the account and by the 7-day `work/` lifecycle rule |
| `brand/u/<userId>/<profileId>/`                           | `logo-<variant>.<ext>`: normalized brand logo variants; private, delivered only through presigned URLs, removed with the profile or the account                                                                                                                                                                                                                                                                                                 |
| `legal-hold/<reviewId>/<sha256>`                          | Content preserved for a child-safety review; write-only, readable by no application role, excluded from every lifecycle rule and never deleted by the account purge ([child-safety runbook](runbooks/child-safety.md))                                                                                                                                                                                                                          |
| `voice/u/<userId>/<voiceId>/`                             | Voice samples and the consent recording; private, never on the CDN                                                                                                                                                                                                                                                                                                                                                                              |
| `knowledge/u/<userId>/<sourceId>/`                        | The uploaded document of a knowledge source, `document.<ext>` with `pdf`, `docx`, `md` or `txt` chosen from the sniffed content; private, never on the CDN, deleted with the source ([rag.md](rag.md))                                                                                                                                                                                                                                          |
| `skills/u/<userId>/<versionId>/`                          | The files of a user skill version, stored as `<index>.<ext>` with the extension chosen from the validated content; private, never on the CDN, removed with the skill or the account ([skills.md](skills.md))                                                                                                                                                                                                                                    |
| `runtime-assets/<assetId>/`                               | `asset.<json\|glb\|png\|jpg\|webp>` and `preview.webp`: curated runtime assets ([ADR 0080](adr/0080-curated-runtime-assets-only.md)); private, never on the CDN, staged into a render only as `window.__runtimeAssets` (section 5b.8). Admins see them through presigned URLs                                                                                                                                                                   |
| `private/u/<userId>/studio/<projectId>/assets/<assetId>/` | `original.<ext>`: a Studio upload after the malware scan, written by the API and only read by the render worker ([`studio.md`](studio.md#11-storage))                                                                                                                                                                                                                                                                                           |
| `media/u/<userId>/studio/<projectId>/assets/<assetId>/`   | `source.mp4` (copy of an imported rendition) and `transcript.json`, written by `studio.screen_asset` on `worker-default`; `proxy.mp4` or `proxy.m4a`, `poster.jpg`, `thumbnails.jpg` and `waveform.json`, written on the `render` queue after screening                                                                                                                                                                                         |
| `media/u/<userId>/studio/<projectId>/exports/<exportId>/` | `video.mp4` (C2PA-signed) and `poster.jpg` of a Studio export, copied here only after the export is `completed`                                                                                                                                                                                                                                                                                                                                 |
| `work/studio-exports/<exportId>/`                         | Checkpointed `encoded.mp4`, `signed.mp4` and the signed `poster.jpg` of a Studio export until delivery; the 7-day `work/` lifecycle rule applies                                                                                                                                                                                                                                                                                                |
| `tts/`                                                    | Cached narration audio (`tts/<hash-prefix>/<hash>.<ext>`)                                                                                                                                                                                                                                                                                                                                                                                       |
| `music/`                                                  | Licensed tracks                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `voice-preview/`                                          | Cached voice preview clips of built-in voices and cloned voices                                                                                                                                                                                                                                                                                                                                                                                 |

The composition is stored as `text/plain`, so a browser that opens its CDN URL shows the text and never executes it on the CDN origin. Aspect labels in keys use `x` instead of `:` (`16x9`).

## 12. Delivery

`MediaDelivery` ([ADR 0028](adr/0028-media-delivery-and-microphone-policy.md)) has two implementations selected by `MEDIA_DELIVERY_MODE`.

**`cloudfront`**

- `GET /v1/media/session` sets `CloudFront-Policy`, `CloudFront-Signature` and `CloudFront-Key-Pair-Id`. The custom policy's resource is `https://cdn.<domain>/media/u/<userId>/*`; the lifetime is `MEDIA_COOKIE_TTL_SECONDS` (default and maximum 3600). The policy is signed with RSA-SHA1 using the private key from settings with `cryptography` (CloudFront requires SHA-1 for signed cookies and URLs) and encoded with CloudFront's URL-safe base64 (`+` → `-`, `=` → `_`, `/` → `~`). Cookies are `Secure`, `HttpOnly`, `SameSite=Lax`, `Path=/` and use the cookie domain from settings.
- Logout, logout from every device and revoking the current session expire the three cookies in the response with the same domain, path and attributes they were set with, only while `MEDIA_DELIVERY_MODE` is `cloudfront`. A copy of a cookie kept elsewhere stays valid until its own expiry, which is why the maximum lifetime is one hour.
- The same signer produces signed URLs for `/share/*`, and `signed_url(key, ttl)` for platforms that download media themselves.
- A user's cookie cannot fetch another user's path: the policy resource is the only access control, and CloudFront rejects anything outside it.

**`presigned`** (local MinIO and any non-AWS deployment)

- `GET /v1/media/session` returns `{ "mode": "presigned" }` and no cookies; rendition responses carry per-asset presigned GET URLs that live for `MEDIA_SIGNED_URL_TTL_SECONDS` (default 900, at most 3600). Both delivery modes check the key against the owner's `media/u/<userId>/` prefix when the caller passes the owner, so an asset row that points at another user's key is never linked. Clients request the rendition list again to refresh them.

Rendition responses include, for the active mode, the playable `url`, the `posterUrl`, the `subtitlesUrl` and the `attribution` of the music track when one was used. Range requests work for seeking in both modes and are verified by a test against MinIO.

## 13. Test bed API

All routes require `render.testbed`, are scoped to the caller's own renders and charge no credits.

| Method and path                               | Purpose                                                                                                                                                                                                                              |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `POST /v1/admin/render/testbed`               | `multipart/form-data` with `composition` (HTML file) and `options` (JSON string of `RenderOptions`); uploaded scene audio travels as extra file parts named in `options.narration.scenes[].audioPart`. Returns `202` with the render |
| `GET /v1/admin/render/testbed/{id}`           | Status, stage, progress, validation report, per-stage timings, error and renditions with playable URLs                                                                                                                               |
| `GET /v1/admin/render/testbed/{id}/events`    | Server-sent events: a snapshot, then every progress message of the render's channel, then the terminal state                                                                                                                         |
| `POST /v1/admin/render/testbed/{id}/cancel`   | Cooperative cancellation                                                                                                                                                                                                             |
| `GET /v1/admin/render/testbed/golden`         | The golden compositions: name, title, description, scene IDs and narration text                                                                                                                                                      |
| `POST /v1/admin/render/testbed/golden/{name}` | Renders a golden composition with `options` in the body; creates the render like `POST /v1/admin/render/testbed`                                                                                                                     |

`RenderOptions`:

```json
{
  "aspects": ["16:9", "9:16", "1:1"],
  "fps": 30,
  "narration": {
    "mode": "synthesize",
    "voiceId": "018f...",
    "scenes": [{ "sceneId": "intro", "text": "Every video begins with a question." }]
  },
  "musicTrackId": null,
  "subtitles": true,
  "burnInSubtitles": false
}
```

For uploaded audio, `narration` is `{ "mode": "upload", "scenes": [{ "sceneId": "intro", "audioPart": "audio-intro" }] }` with the audio in the multipart part of that name. `aspects` has one to three unique values, `fps` defaults to `RENDER_FPS`, and `burnInSubtitles` requires `subtitles`. The request carries `voiceId`; the stored options carry the resolved voice (`voiceId`, `provider`, `providerVoiceId`, `language`) and the concrete `fps`, plus `musicTrackId`. A render has at most 60 scenes, 2,000 characters per scene and 20,000 characters in total.

`POST /v1/admin/render/testbed/golden/{name}` takes `voiceId`, `aspects` (default all three), `fps`, `musicTrackId`, `subtitles` and `burnInSubtitles`; the narration comes from the golden `narration.json`. Names are checked against the directory listing, so a path never leaves `RENDER_GOLDEN_DIRECTORY` (default `apps/server/tests/fixtures/compositions`). `GET /v1/admin/render/testbed/music-tracks` lists the active tracks (`id`, `title`, `mood`, `bpm`, `durationMs`, `attribution`) for the picker. Creation is limited by the `render.create` policy (10 per hour per user), the multipart body to 128 MiB with a 4 MiB composition and 25 MiB per audio part, and a part that no scene names is rejected as an extra field. The body is read as a counted stream: a declared `Content-Length` above the cap is refused with `413` before any read, and a longer stream is cut off at the cap instead of being spooled to disk. Voice and music uploads use the same parser (`modules/media/bounded_upload.py`) with their own caps (`VOICES_SAMPLE_MAX_BYTES` and 50 MiB), and read the body only after authentication and rate limiting. The proxy adds `request_body { max_size 160MiB }` to the API site as a backstop above the largest cap (128 MiB); keep `VOICES_SAMPLE_MAX_BYTES` below that value or raise the proxy limit with it. Rejected audio answers `render_audio_rejected` with the reason in `reason`.

`GET /v1/admin/render/testbed/{id}/events` sends `event: snapshot` first, then `event: progress` for each message of the render's channel, `: heartbeat` comments every 15 seconds, and ends after the terminal message or when the client disconnects. It re-reads the render every 10 seconds, so a lost message cannot leave it hanging. Each user may hold at most 5 streams at once (a Redis sorted set of leases per user, 90-second lease renewed every 10 seconds, released when the stream ends); the sixth opens `429 too_many_streams`. The stream re-resolves the user's permissions before the snapshot and at every 10-second check, and ends silently when `render.testbed` was revoked.

User-facing reads for renders and their renditions are `GET /v1/renders/{renderId}` and `GET /v1/renders/{renderId}/renditions`, scoped to the owner. Phase 9 adds job endpoints on top.

## 14. Golden compositions

`apps/server/tests/fixtures/compositions/<name>/` holds `composition.html` and `narration.json` (`{ "language", "scenes": [{ "sceneId", "text" }] }`). They are the reference examples for Phase 9's skills and the inputs of the engine tests and the admin one-click runs. The worker image copies the directory to `/app/golden` and `RENDER_GOLDEN_DIRECTORY` points at it.

| Name                  | Shows                                                     |
| --------------------- | --------------------------------------------------------- |
| `kinetic-typography`  | Words appearing in sync with narration (`ctx.at`)         |
| `flow-diagram`        | A diagram that builds one step at a time, SVG draw        |
| `code-walkthrough`    | Code with line highlighting following the narration       |
| `data-structure`      | An array or tree operation animated step by step          |
| `comparison-split`    | A split-screen comparison that stacks in portrait         |
| `css-animation-scene` | CSS animation and transitions driven by the frozen clock  |
| `responsive-scene`    | One scene that is laid out correctly in all three aspects |

`runtime@1.1` goldens live under `compositions/v1_1/<name>/`. Their `narration.json` adds `brand: { introMs, outroMs }`, and the tests stage generated media for them; the admin one-click catalog lists only top-level folders, so they do not appear there.

| Name            | Shows                                                                                                                            |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `branded-media` | Brand intro, a background image under brand-coloured text, a looping frame sequence, the end card with credits and the watermark |

`runtime@1.2` goldens live under `compositions/v1_2/`. `compositions/v1_2/components/<group>/` (`text`, `layout`, `data`, `tech`, `math`, `media`, `three-d`, `style`) holds `scenes.json` (the `scene-module@2` modules), `narration.json` and the composed `composition.html` for every component; `tests/component_goldens.py` regenerates them and a unit test fails when one is stale. `tests/integration/engine/render/test_runtime_v1_2_components.py` checks each in all three aspects (clean and valid including the validator's determinism re-capture, identical frames in any seek order on one page, two complete single-page captures frame-identical; it does not assert that two fresh pages or parallel and single-page capture agree, see section 6), and `test_runtime_v1_2_adapters.py` builds one scene per library and checks that it seeks to identical frames in any order and on any page. The existing goldens and their determinism tests are unchanged.

## 15. Configuration

| Variable                                                                                           | Default              | Meaning                                                                                                                                                                                              |
| -------------------------------------------------------------------------------------------------- | -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `RENDER_FPS`                                                                                       | `30`                 | Frame rate                                                                                                                                                                                           |
| `RENDER_X264_CRF`, `RENDER_X264_PRESET`                                                            | `20`, `veryfast`     | x264 quality and speed; presets from `veryfast` to `veryslow` (the faster presets drop the High profile)                                                                                             |
| `RENDER_PARALLEL_PAGES`                                                                            | CPU count (max 8)    | Pages capturing chunks in parallel                                                                                                                                                                   |
| `RENDER_CHUNK_SECONDS`                                                                             | `5`                  | Length of a capture chunk and its segment                                                                                                                                                            |
| `RENDER_SCENE_PADDING_MS`                                                                          | `400`                | Silence between scenes                                                                                                                                                                               |
| `RENDER_TAIL_MS`                                                                                   | `1000`               | Hold of the final frame                                                                                                                                                                              |
| `RENDER_MAX_DURATION_MS`                                                                           | `120000`             | Maximum narration duration                                                                                                                                                                           |
| `RENDER_POSTER_MS`                                                                                 | `2000`               | Poster frame time                                                                                                                                                                                    |
| `RENDER_PAGE_LOAD_TIMEOUT_SECONDS`, `RENDER_READY_TIMEOUT_SECONDS`, `RENDER_FRAME_TIMEOUT_SECONDS` | `15`, `15`, `10`     | Sandbox timeouts                                                                                                                                                                                     |
| `RENDER_STAGE_TIMEOUT_SECONDS`                                                                     | `1800`               | Wall-clock limit per stage                                                                                                                                                                           |
| `RENDER_STALL_SECONDS`                                                                             | `900`                | Age of the last progress update before a render counts as stalled                                                                                                                                    |
| `RENDER_MIN_FREE_DISK_MB`                                                                          | `2048`               | Free space required before capture                                                                                                                                                                   |
| `RENDER_BROWSER_MEMORY_MB`                                                                         | `768`                | JavaScript heap limit of the browser                                                                                                                                                                 |
| `RENDER_WORK_DIRECTORY`                                                                            | system temp          | Parent of per-render temporary directories                                                                                                                                                           |
| `RENDER_GOLDEN_DIRECTORY`                                                                          | repository fixtures  | Directory of golden compositions                                                                                                                                                                     |
| `APP_ROLE`                                                                                         | `service`            | `render_worker` for the render worker: deployed validation then skips the auth, billing, Turnstile, catalog, CORS, pagination and CloudFront signing-key requirements, which that process never uses |
| `RENDER_FFMPEG_PATH`, `RENDER_FFPROBE_PATH`                                                        | `ffmpeg`, `ffprobe`  | Binaries                                                                                                                                                                                             |
| `RENDER_MAX_LIBRARIES_PER_SCENE`                                                                   | `3`                  | Most registry libraries one scene may declare, GSAP not counted; the platform setting `render.max_libraries_per_scene` can only lower it                                                             |
| `RENDER_MAX_LIBRARY_BYTES`                                                                         | `6291456`            | Most bytes of library files one composition may load (every file of the loaded non-GSAP libraries, fonts included)                                                                                   |
| `RENDER_WEBGL_PARALLEL_PAGES`                                                                      | `2`                  | Most pages capturing a WebGL composition at once                                                                                                                                                     |
| `RENDER_WEBGL_PAGE_MEMORY_MB`                                                                      | `512`                | Memory budget per WebGL page; available memory divided by it caps the pages                                                                                                                          |
| `RENDER_MAX_DRAW_CALLS`, `RENDER_MAX_TRIANGLES`                                                    | `400`, `1500000`     | three.js draw calls and triangles per frame before `scene_too_heavy`                                                                                                                                 |
| `RENDER_MAX_TEXTURE_BYTES`                                                                         | `268435456`          | Estimated texture memory per scene (three.js and PixiJS) before `scene_too_heavy`                                                                                                                    |
| `RENDER_MAX_PIXI_OBJECTS`                                                                          | `20000`              | PixiJS display objects per scene before `scene_too_heavy`                                                                                                                                            |
| `RENDER_MAX_RUNTIME_ASSET_BYTES`                                                                   | `16777216`           | Total curated runtime asset bytes injected into one render (`runtime_assets_too_large`); also caps one curated upload                                                                                |
| `MEDIA_DELIVERY_MODE`                                                                              | `presigned`          | `cloudfront` or `presigned`                                                                                                                                                                          |
| `CDN_DOMAIN`, `CLOUDFRONT_KEY_PAIR_ID`, `CLOUDFRONT_PRIVATE_KEY`                                   | none                 | CloudFront host, key pair ID and PEM RSA private key; required in `cloudfront` mode                                                                                                                  |
| `MEDIA_COOKIE_DOMAIN`                                                                              | `AUTH_COOKIE_DOMAIN` | Domain of the signed cookies                                                                                                                                                                         |
| `MEDIA_COOKIE_TTL_SECONDS`, `MEDIA_SIGNED_URL_TTL_SECONDS`                                         | `3600`, `900`        | Cookie and presigned URL lifetimes; each at most 3600 seconds                                                                                                                                        |

Platform settings (admin settings API, not environment): `render.runtime_1_2_enabled` (whether the generator writes `scene-module@2`; on in `local` and `ci`, off elsewhere by default), `render.max_libraries_per_scene` (3, 0 to 10), `render.max_job_weight` (60, 1 to 1000) and `charging.library_weight_percent` (0) ([`ai-pipeline.md`](ai-pipeline.md) section 11).

Audio and voice settings are in [`audio.md`](audio.md).

## 16. Benchmark

`apps/server/scripts/benchmark_render.py` renders a synthetic composition (11 scenes, 65.4 seconds, fake narration timings) end to end through capture, segment encoding, join, mux and output verification for each aspect, and prints the time per video minute.

```
python scripts/benchmark_render.py --duration 60 --fps 30 --pages 8
```

Measured on a development machine (8 logical CPUs, Windows 11, Chromium headless shell 153, ffmpeg master build, `RENDER_PARALLEL_PAGES=8`, `RENDER_X264_PRESET=veryfast`, `RENDER_X264_CRF=20`, 30 fps):

| Aspect | Frames | Wall time | Seconds per video minute | Frames per second |
| ------ | ------ | --------- | ------------------------ | ----------------- |
| 16:9   | 1,962  | 164.8 s   | 148.8                    | 12.1              |
| 9:16   | 1,962  | 169.7 s   | 153.2                    | 11.7              |
| 1:1    | 1,962  | 126.3 s   | 114.1                    | 15.8              |

All three aspects render a 65-second 1080p video in under the 3-minute target on this machine, with a margin of about 1.2 times.

**Profile of one frame in a single page:** about 170 ms, made of roughly 80 ms for the seek and the page render, 50 ms for the CDP PNG screenshot, 27 ms for the two animation frames and 9 ms for the clock step. With eight pages the Chromium renderers and the ffmpeg PNG decode plus x264 encode compete for the same eight cores, so the run is CPU bound, not I/O bound. The bottleneck is the browser, not ffmpeg.

**Ways to gain headroom if the staging instance misses the target:** more cores (capture scales close to linearly with `RENDER_PARALLEL_PAGES` until the CPU saturates), caching frames of scenes that do not change, or a faster x264 preset such as `veryfast` already in use. JPEG intermediates would be faster but change the pixels and the color conversion, so they are not used.

The target on the staging instance (a 60-second, 1080p, 30 fps render per aspect in at most 3 minutes) is measured by running the same script on the `worker-render` host after deployment; record the result here when it is run.

### 16.1 Libraries

The render-cost weight of a library is the render time of a 10-second 1080p scene that uses it, divided by the render time of the same scene with GSAP only, rounded to a whole number. The method, for each registry library and each 3D component:

1. Compose one `scene-module@2` per library that keeps the library busy for the whole scene (a rotating textured GLB for `three`, a few thousand particles for `pixi`, a playing curated icon for `lottie`, a seeked timeline for `anime`, a full-stage generative drawing for `canvas2d` with `noise`, a chart, a formula and a sketched diagram for `d3`, `katex` and `rough`), with 10 seconds of narration timing.
2. Render it on the `worker-render` host of staging in 16:9 at 30 fps with the production settings (`RENDER_PARALLEL_PAGES`, `RENDER_WEBGL_PARALLEL_PAGES`, `RENDER_X264_PRESET`), three times, and keep the median wall time of the capture and encoding stages.
3. Divide by the GSAP-only scene's median, round, and set `renderCostWeight` in `packages/runtime-vendor/libraries.mjs` (or `renderCostWeight` in `components/catalog.json`), then regenerate the registry.

`scripts/benchmark_libraries.py` implements steps 1 and 2 for capture only (page load, seeks and screenshots; encoding is out of scope because it does not depend on the library). It captures every frame of each library's scene through the real sandbox, the WebGL libraries in the separate SwiftShader browser exactly as production does, and reports seconds per video second, milliseconds per frame and the measured weight. Because every library scene also loads GSAP and `scene_weight` already adds 1 for it, set `renderCostWeight` to the measured weight minus 1, never below 1. Run it on staging with `uv run python scripts/benchmark_libraries.py --seconds 10 --fps 30 --pages 1 --runs 3`.

Local measurement, 2026-11-12, Windows development machine with 8 CPUs, one capture page, one run (indicative only; the WebGL probe reported `ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero)))` with WebGL 2 available):

| Library  | Scene libraries       | ms per frame | s per video s | Ratio to GSAP | Weight in use |
| -------- | --------------------- | ------------ | ------------- | ------------- | ------------- |
| gsap     | gsap                  | 91.1         | 2.733         | 1.00          | 1             |
| three    | gsap, three           | 151.5        | 4.544         | 1.66          | 6             |
| pixi     | gsap, pixi            | 109.6        | 3.288         | 1.20          | 4             |
| canvas2d | gsap, canvas2d, noise | 100.6        | 3.017         | 1.10          | 2             |
| noise    | gsap, noise           | 84.2         | 2.526         | 0.92          | 1             |
| anime    | gsap, anime           | 82.8         | 2.485         | 0.91          | 1             |
| d3       | gsap, d3              | 71.7         | 2.151         | 0.79          | 1             |
| rough    | gsap, rough           | 70.8         | 2.123         | 0.78          | 1             |
| lottie   | gsap, lottie          | 70.6         | 2.119         | 0.78          | 2             |
| katex    | gsap, katex           | 70.6         | 2.118         | 0.77          | 1             |

On this machine 3D on SwiftShader costs about 1.7 times a GSAP scene, so CPU rendering is fast enough and the GPU worker of [`infrastructure.md`](infrastructure.md) is not needed now. The weights in use stay at the initial design values of [`render-libraries.md`](render-libraries.md) section 1, which are higher than these ratios and therefore keep the job budgets conservative, until the staging run replaces them. During component development, building a PMREM from a 2048-pixel environment map took more than 10 seconds on SwiftShader and failed the frame with `shader_timeout`, which is why `deviceMockup3D` downscales environment maps to 512 pixels.
