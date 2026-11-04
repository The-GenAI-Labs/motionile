# Motionile runtime@1 for external authors

Motionile turns a storyboard and one `scene-module@1` object per scene into a narrated video. Narration is recorded first. Motionile then wraps your modules in a single HTML page, loads that page in an isolated browser once for every requested aspect ratio, seeks a paused animation timeline frame by frame and encodes the frames together with the recorded voice. You never write the page yourself.

## How your module is placed

- Every scene gets a section element carrying the class `mo-scene` plus the root class `mo-s-<sceneId>` and the attribute `data-scene="<sceneId>"`. Inside your builder that element is `ctx.root`.
- The CSS you send is inserted in its own style block. Start every selector with `.mo-s-<sceneId>` so it cannot touch other scenes.
- An asset `{ "id": "<assetId>", "svg": "<svg ...>...</svg>" }` is inserted into the scene root wrapped in `<div data-asset="<assetId>">`. Look it up with `ctx.root.querySelector('[data-asset="<assetId>"]')`.
- The page loads GSAP core as the global `gsap` together with the Motionile runtime. Plugins are not loaded for assembled scenes.
- Scenes are stacked on top of each other. The runtime reveals a scene only while its time range plays; a hidden scene keeps its layout, so measuring elements works.

## The context your builder receives

`builder` is the body of a synchronous function whose only parameter is `ctx`. Every time below is in seconds counted from the first moment of the scene.

- `ctx.id` and `ctx.index` identify the scene and its zero-based place in the storyboard.
- `ctx.root` is the scene section described above.
- `ctx.duration` is how long the scene lasts, including the short pause that follows its narration.
- `ctx.text` holds the narration of the scene, and `ctx.words` lists every spoken word as `{ index, text, start, end }`.
- `ctx.at(target)` returns when a word begins and `ctx.end(target)` when it finishes. Pass a word index or a piece of word text (matched without regard to case). A second argument selects a later occurrence, so `ctx.at("cache", 1)` is the second "cache". When nothing matches the call throws and the render fails, so only look up words that your narration really contains.
- `ctx.aspect` is `"16:9"`, `"9:16"` or `"1:1"`; `ctx.stage` gives `{ width, height }` and `ctx.safeArea` gives `{ x, y, width, height }` in pixels.
- `ctx.timeline` is the GSAP timeline of this scene; its zero is the scene start. Add all of your tweens to it.

The page is loaded separately for each aspect and your builder runs once per load, so it can choose a different layout per aspect by testing `ctx.aspect`.

## Canvas sizes and safe insets

- 16:9 renders at 1920 by 1080. Keep text 96 px from the left and right edges, 64 px from the top and 160 px from the bottom.
- 9:16 renders at 1080 by 1920. Keep text 72 px from each side, 160 px from the top and 420 px from the bottom.
- 1:1 renders at 1080 by 1080. Keep text 72 px from each side and the top, and 200 px from the bottom.

The large bottom inset leaves room for burned-in subtitles. The insets are available as `--mo-safe-left`, `--mo-safe-right`, `--mo-safe-top` and `--mo-safe-bottom`, and `--mo-unit` equals one percent of the shorter canvas side.

## Design tokens

Use the CSS variables of the runtime instead of literal colours, so the chosen style can restyle your scene.

- Surfaces: `--mo-bg` for the page, `--mo-surface` and `--mo-elevated` for cards.
- Lines: `--mo-border`.
- Text: `--mo-text` for primary copy, `--mo-text-secondary` and `--mo-text-muted` for quieter copy.
- Emphasis and state: `--mo-accent`, `--mo-success` and `--mo-danger`.
- Type families: `--mo-font` and `--mo-font-mono`.

Type sizes in pixels, written as 16:9, then 9:16, then 1:1:

- `--mo-text-small` is 28, 34 and 30, and it is also the smallest size validation accepts.
- `--mo-text-body` is 36, 44 and 40 for running copy.
- `--mo-text-subtitle` is 48, 60 and 54 for secondary headings.
- `--mo-text-title` is 72, 88 and 80 for scene headings.
- `--mo-text-display` is 120, 140 and 128 for single hero words or numbers.
- `--mo-text-code` is 30, 34 and 32 for code.

Fonts ship Latin and Devanagari glyphs only (Geist, Geist Mono, Noto Sans and Noto Sans Devanagari). Draw arrows and other symbols with SVG or CSS shapes.

## Layout helpers

The stage element is a CSS size container named `stage`, so `@container stage (aspect-ratio <= 1)` targets portrait and square canvases and `@container stage (aspect-ratio < 1)` targets portrait only. Helper classes you can put on elements you create: `mo-center`, `mo-stack`, `mo-row`, `mo-split` (side by side in landscape, stacked otherwise), `mo-card`, `mo-code`, `mo-title`, `mo-body`, `mo-caption`, `mo-muted`, `mo-accent` and `mo-safe`. The scene root has no display value of its own; set one in your CSS, for example `display: flex`.

## What the page may not do

- Reach the network in any way. Images are inline SVG assets or `data:` image URIs; there are no external fonts, scripts, stylesheets or links.
- Depend on wall-clock time or chance. The clock is frozen and random numbers are seeded, yet anything visible must follow from timeline time alone.
- Start animations from callbacks, timers or `requestAnimationFrame`. Place tweens on `ctx.timeline` at fixed positions instead.
- Reach outside its own scene root or rely on the order of scenes in the page.
