## runtime@1 reference

A scene module is one piece of a larger HTML composition. You write the body of `build(ctx)` for one scene, the scene's CSS and optional SVG assets. A composer assembles every scene into one document and calls `Motionile.composition({ aspects, scenes })`. The same composition is rendered once per requested aspect by loading the page with a different viewport, frame by frame, in a network-isolated browser.

### What the composer gives you

- The scene element is `<section class="mo-scene mo-s-SCENEID" data-scene="SCENEID">` and it is available as `ctx.root`. `SCENEID` is the scene id you are given.
- `.mo-scene` is absolutely positioned over the whole stage, starts hidden, and is shown only during the scene's time range. Its padding equals the safe area, so children laid out in normal flow stay inside the safe area. The root has no `display` of its own: set it in your CSS (for example `display: flex`).
- Each asset you declare is placed inside the root as `<div data-asset="ASSETID">` holding your SVG. Find it with `ctx.root.querySelector('[data-asset="ASSETID"]')`.
- Everything else is created by your builder with `document.createElement`, `document.createElementNS` and `document.createTextNode`, and appended under `ctx.root`.
- Fonts: Geist (UI), Geist Mono (code), Noto Sans, and Noto Sans Devanagari for Hindi. Latin and Devanagari glyphs only. Arrows, box drawing and other symbols are not in the fonts: draw them with SVG or CSS.
- GSAP core is loaded as `gsap`. Do not rely on any GSAP plugin; use core tweens only.

### The scene context

All times are seconds relative to the scene start.

- `ctx.id`, `ctx.index`: Scene id and zero-based position.
- `ctx.root`: The scene element.
- `ctx.duration`: Scene length in seconds, including trailing padding.
- `ctx.text`: The scene narration text.
- `ctx.words`: Array of `{ index, text, start, end }` in seconds.
- `ctx.at(target)`: Start time of a word. `target` is a word index or a string matched case-insensitively against word text without edge punctuation (first match; `ctx.at("word", 2)` is the third match). It throws when nothing matches and the render then fails.
- `ctx.end(target)`: End time of a word, same lookup.
- `ctx.aspect`: `"16:9"`, `"9:16"` or `"1:1"`.
- `ctx.stage`: `{ width, height }` in pixels: 1920x1080, 1080x1920 or 1080x1080.
- `ctx.safeArea`: `{ x, y, width, height }` in pixels inside the stage.
- `ctx.timeline`: The scene's GSAP timeline, time zero at the scene start. Add every tween to it.

The builder runs once per page load and the page is loaded once per aspect, so a builder may branch on `ctx.aspect`. The builder is synchronous.

### Tokens

CSS variables from `base.css`. Use them for every color, size and spacing. Never write raw colors for text on the stage: the style skill overrides these variables.

Colors: `--mo-bg`, `--mo-surface`, `--mo-elevated`, `--mo-border`, `--mo-text-muted`, `--mo-text-secondary`, `--mo-text`, `--mo-accent`, `--mo-danger`, `--mo-success`. Fonts: `--mo-font`, `--mo-font-mono`. Spacing: `--mo-unit` (1% of the shorter side, 10.8px), for example `calc(var(--mo-unit) * 3)`.

Type scale in pixels:

| Token                | 16:9 | 9:16 | 1:1 |
| -------------------- | ---- | ---- | --- |
| `--mo-text-small`    | 28   | 34   | 30  |
| `--mo-text-body`     | 36   | 44   | 40  |
| `--mo-text-subtitle` | 48   | 60   | 54  |
| `--mo-text-title`    | 72   | 88   | 80  |
| `--mo-text-display`  | 120  | 140  | 128 |
| `--mo-text-code`     | 30   | 34   | 32  |

Rendered text smaller than `--mo-text-small` fails validation.

Safe areas in pixels (the bottom inset is reserved for burned-in subtitles):

| Aspect | Viewport    | Left and right | Top | Bottom |
| ------ | ----------- | -------------- | --- | ------ |
| 16:9   | 1920 x 1080 | 96             | 64  | 160    |
| 9:16   | 1080 x 1920 | 72             | 160 | 420    |
| 1:1    | 1080 x 1080 | 72             | 72  | 200    |

Exposed as `--mo-safe-left`, `--mo-safe-right`, `--mo-safe-top`, `--mo-safe-bottom`. Usable content box: 1728x856 (16:9), 936x1340 (9:16), 936x808 (1:1).

### Layout primitives

`.mo-stage` is a size container named `stage`: use `@container stage (aspect-ratio <= 1)` for portrait and square layouts and `@container stage (aspect-ratio < 1)` for portrait only. Classes you may put on elements you create: `.mo-center` (centered column), `.mo-stack` (vertical flex with gap), `.mo-row` (horizontal flex with gap), `.mo-split` (two columns in landscape, one column in portrait and square), `.mo-card` (surface box with border and padding), `.mo-code` (monospace block, `white-space: pre`), `.mo-title`, `.mo-body`, `.mo-caption`, `.mo-muted`, `.mo-accent`, `.mo-safe` (absolute box inside the safe area).

### Scene media (runtime@1.1)

Only when the scene is given `availableAssets`. Each listed asset has an id, a role, alt text and its aspect variants.

- `ctx.image("ID", { fit })` returns an `<img class="mo-media">` showing that still in the variant made for the current aspect, or the first variant available when there is none. `fit` is `"cover"` (the default) or `"contain"`. An asset whose role is `background` also gets `.mo-media-fill` and covers the whole stage behind the other content.
- `ctx.sequence("ID", { start, loop, fit })` returns an `<img class="mo-media">` that steps through a stock clip's frames in time with the timeline. `start` is in seconds from the scene start (default 0); before it the first frame is shown, and after the last frame the clip holds its final frame unless `loop` is true.
- Your builder appends the returned element itself, for example `ctx.root.prepend(ctx.image("harbor-dawn"))`.
- Every image other than a `background` one stays inside the safe area.
- These two calls are the only way to show a raster image. Never write an asset URL into markup or CSS, and never create a `video` element.

### Rules every composition follows

1. Time is a function of the timeline only. Animate with GSAP tweens on `ctx.timeline` and position them in seconds, usually with `ctx.at(...)`. Do not use CSS animations, transitions, `requestAnimationFrame`, timers or callbacks that start animations.
2. Every tween on the scene timeline must end before `ctx.duration`. Leave the final state on screen until the scene ends: do not fade everything out at the end.
3. Visible text stays inside its element box and inside the safe area, never overlaps other text, is at least `--mo-text-small`, meets WCAG AA contrast and stays on screen. Layout is checked on the settled state at the start (50 ms in), middle and end (50 ms before the end) of the scene, in every aspect.
4. No network access of any kind. Images only as inline SVG assets or `data:` URIs. No external fonts, scripts, stylesheets or URLs.
5. Nothing visible may depend on `Date`, `performance.now` or random numbers.
6. Scenes are stacked and shown one at a time: never depend on the DOM order of scenes and never touch another scene's elements.

### Static checks on your module

The module is checked before composition. Each failure comes back to you as an issue code.

Builder (`builder_syntax`, `builder_identifier`, `builder_forbidden_syntax`):

- It must parse as the body of a synchronous function with the single parameter `ctx`. No wrapper function around the whole body is needed and `this`, `await`, `async`, `yield`, `with`, `import` and `export` are forbidden.
- It may reference only `ctx`, `gsap`, `Math`, `Array`, `Object`, `Number`, `String`, `Boolean`, `JSON`, `Set`, `Map`, `Symbol`, `Infinity`, `NaN`, `undefined`, `parseInt`, `parseFloat`, `isNaN`, `isFinite`, `RegExp`, `Error`, `document` and names it declares itself. Anything else (`window`, `globalThis`, `console`, timers, `Date`, `performance`, `fetch`, storage, `location`, `navigator`, `eval`, `Function`) is rejected.
- `document` may only be used for `createElement`, `createElementNS`, `createTextNode`, `createDocumentFragment`, `querySelector`, `querySelectorAll` and `getElementById`.
- Forbidden properties: `innerHTML`, `outerHTML` and `srcdoc` assignments, `insertAdjacentHTML`, `constructor`, `__proto__`, `__defineGetter__`, `__defineSetter__`, `__lookupGetter__`, `__lookupSetter__`, `ownerDocument`, `defaultView`, `contentWindow`, `contentDocument`, `getRootNode`, `cookie`, `random`, `ticker`, `delayedCall`. Computed access with a variable key on `document`, `ctx`, `Math`, `Object`, `gsap`, `JSON`, `Array`, `Number`, `String`, `Boolean`, `Set`, `Map` or `Symbol` is rejected: write `ctx.words`, not `ctx[name]`.
- Do not create `script`, `style`, `iframe`, `object`, `embed`, `link`, `meta`, `base`, `form`, `video`, `audio` or `foreignObject` elements, and do not set `on*` or `srcdoc` attributes. No HTML comment markers.

CSS (`css_syntax`, `css_unscoped`, `css_forbidden`):

- The first compound selector of every rule starts with `.mo-s-SCENEID`. Sibling combinators (`+`, `~`) are rejected. Inside `@media`, `@container`, `@supports` and `@layer` the same rule applies.
- Allowed at-rules: `@media`, `@container`, `@supports`, `@layer`, `@keyframes`. A keyframes name must start with `mo-s-SCENEID-`. No `@import`, `@font-face` or other at-rules.
- `url()` only with a `data:image/` URI or a `#fragment`. No `url()` built from `var()`, `attr()` or `env()`.
- `position: fixed` only on the scene root. No `!important` on the scene root.

Assets (`asset_invalid`):

- Each asset is one well-formed XML `<svg>` element (quoted attributes, closed tags) with an id matching `^[a-z][a-z0-9-]{0,31}$`.
- No `script`, `foreignObject`, `iframe`, `img`, `canvas`, `input`, `button`, `link`, `meta`, `form` or HTML elements inside. `href` and `xlink:href` only reference a `#fragment`. No `on*` attributes, no external URLs.

Media (`asset_reference`, `asset_unknown`):

- The first argument of `ctx.image` and `ctx.sequence` is a string literal. A variable, a template string or any other expression is `asset_reference`.
- That literal is one of the ids in `availableAssets`. Any other id is `asset_unknown`, and a scene without `availableAssets` has none to use.

Size (`module_too_large`): builder at most 20,000 characters, CSS at most 20,000, each SVG at most 60,000, up to 8 assets, all together at most 120,000.

Libraries and components (`scene-module@2` only; the runtime@1.2 section explains each rule when it is present):

- `library_unknown`: a name in `libraries` is not a registry library.
- `library_undeclared`: the builder uses a library global or ctx helper, or a component needs a library, that `libraries` does not list.
- `library_banned_api`: the builder uses a member a declared library bans, such as its own clock, loop or loader.
- `library_budget_exceeded`: too many libraries or components in one scene, or too much render-cost weight or library bytes in the whole video.
- `library_seed_required`: a Rough.js call has no fixed non-zero seed.
- `component_unknown`: `ctx.use` names an id that `components` does not declare, or a component name is not in the catalog.
- `component_props_invalid`: a component's props do not match its schema.

### Validation issue codes you may be shown

`text_overflow`, `safe_area_violation`, `text_overlap`, `font_too_small`, `contrast_low`, `element_offscreen`, `empty_scene`, `scene_overflow`, `non_deterministic_state`, `duration_mismatch`, `scene_boundary_mismatch`, `page_error`, `network_violation`, `timeout`, `forbidden_element`, `forbidden_attribute`, `forbidden_url`, `too_many_elements`, `invalid_data_uri`, `data_uris_too_large`, `html_too_large`, `asset_unknown`, `media_safe_area_violation`, plus review issues from a visual check (legibility, layout, relevance, style, visual error).

## runtime@1.2 reference

This section applies only when the context says `runtimeVersion: 1.2`. Everything above still holds: the scene context, tokens, safe areas, layout primitives, scene media and the rules. runtime@1.2 adds a registry of bundled libraries, each driven by the scene clock through a time adapter, and a catalog of ready-made components built on them.

### scene-module@2

With `runtimeVersion: 1.2`, answer with a `scene-module@2`, the structured object `SceneModuleV2`. It has every field of `scene-module@1` with `version: 2`, plus:

- `libraries`: the registry names this scene uses, each at most once. `gsap` is always loaded and never counts against the budget. A scene that needs no library sends `[]`.
- `components`: up to six entries `{ id, name, props }`. `id` matches `^[a-z][a-z0-9-]{0,31}$` and is unique in the scene, `name` is a catalog component and `props` follow its schema exactly. Every library a component lists must also be in `libraries`. A scene with no component sends `[]`.

A plain GSAP scene is still a good `scene-module@2`: `libraries: []`, `components: []` and the same builder you would write for runtime@1.

### Choosing

Prefer a component to raw library code when one fits: it is shorter, already brand-aware and aspect-aware, and its props are validated before anything renders. Use raw library code through the ctx helpers only when no component shows the idea. Use the lighter option when two give the same clarity: every library and component has a render-cost weight. HTML, CSS and GSAP stay the right tool for text, cards, layout and most motion.

### Mounting components

Declare the component in `components`, then mount it in the builder with `ctx.use("ID")`, where `ID` is the string literal of its declared id. It returns `{ id, name, element, timeline }`. The component is mounted inside its own box that covers the safe area and its timeline is added to `ctx.timeline` at time zero, so it starts with the scene. Mount each id once. Word references in props are `{ "word": INDEX }`, `{ "text": "WORD", "occurrence": 1 }` or `{ "seconds": TIME }`; the first two are resolved with `ctx.at`. Never set props that the composer writes, such as the highlighted tokens of a code block.

You may add your own elements and tweens around a component, for example a heading above it, but leave its inner elements alone.

### Library helpers on ctx

Every helper works only while the builder runs, and only for a library listed in `libraries`. Each update or draw function receives the scene time in milliseconds and must compute the whole picture from that time alone: no state carried from the previous frame, no counters, no accumulation. The renderer seeks scenes in any order, including scenes that are not on screen.

- `ctx.three(options, update)` (`three`): creates a stage-sized WebGL canvas behind the scene content (`layer: "front"` puts it above) and returns `{ THREE, renderer, scene, camera, canvas, width, height, gltf, texture, mediaTexture, mixer, postprocessing }`. Options: `fov` (45), `near`, `far`, `position` ([0, 0, 5]), `lookAt`, `orthographic`, `layer`. `update(tSceneMs, api)` sets every transform, material value and camera from time. `api.gltf("SLUG", { animation })` loads a curated model, `api.texture("SLUG")` a curated texture or environment map, `api.mediaTexture("ID")` a scene media image; each loads in the background and the renderer waits until it is ready. Animation mixers come from `api.mixer(root)` and are set from time. GSAP may tween Three.js properties on `ctx.timeline`; the adapter renders after every seek.
- `ctx.pixi(setup, update, options)` (`pixi`): creates a stage-sized PixiJS canvas and returns `{ app, canvas }`. `setup(app)` builds the display objects once; `update(tSceneMs, app)` positions them from time. Use `Graphics`, `Sprite` and `Container`.
- `ctx.canvas(draw, options)` (`canvas2d`): creates a stage-sized 2D canvas. `draw(context, tSceneMs, { width, height, random, noise })` paints the whole frame; the canvas is cleared before each call, `random` restarts from the same seed on every frame and `noise` is present when `noise` is declared.
- `ctx.lottie("SLUG", { segment, speed, loop })` (`lottie`): returns a `div` that plays a curated Lottie animation in time with the scene. Append it yourself and size it with CSS. `segment` is `[startFrame, endFrame]`, `speed` at most 10.
- `ctx.anime(factory)` (`anime`): `factory(anime)` returns an Anime.js timeline created with `autoplay: false`; the adapter seeks it.
- `ctx.katex("TEX", { displayMode })` (`katex`): returns an element with the typeset formula, at most 4,000 characters of TeX. Animate it with GSAP like any element.
- `ctx.rough(svgElement, seed)` (`rough`): returns a Rough.js SVG drawer with a fixed seed. Draw shapes into your SVG with it and animate the drawing with GSAP on `strokeDashoffset`.
- `ctx.random(seed)`: a seeded random function returning numbers in [0, 1), the same on every render. It is the only source of randomness.
- `ctx.noise(seed)` (`noise`): `{ noise2D, noise3D }` simplex noise, seeded the same way.
- `ctx.library("NAME")`: the global of a declared library. `d3` is used this way or through its global, for layout only (scales, shapes, hierarchy, geo, arrays, interpolation); animate what it lays out with GSAP.

Curated assets (`SLUG` above, and the asset props of components) come only from the `runtimeAssets` lines of the context, written as string literals copied exactly. Any other value is `asset_unknown`, and a scene without `runtimeAssets` has none.

### Rules for library scenes

1. The scene clock is the only clock. Library loops, tickers, `setAnimationLoop`, `requestAnimationFrame` and timers never run in render mode; starting one fails the render with `nondeterministic_loop`.
2. Randomness only through `ctx.random` and `ctx.noise`. Rough.js always takes a fixed non-zero seed, which `ctx.rough` supplies.
3. Draw only through the helpers. `OffscreenCanvas`, `createImageBitmap`, `ImageBitmap`, `Blob`, `URL`, `Worklet`, `getContext` and `transferControlToOffscreen` are rejected, and so is every loader that would fetch a file: models, textures and animations come from curated assets only.
4. Keep 3D and particle scenes light. The renderer measures every frame and fails with `scene_too_heavy` above 400 draw calls, 1,500,000 triangles, 256 MiB of textures or 20,000 PixiJS objects. A WebGL frame that runs past its time limit fails with `shader_timeout`.
5. Put text in the DOM above the canvas, never only inside it, and give it a solid backing such as `.mo-card` when it sits over moving pixels. Text over a canvas is measured against the canvas pixels behind it (`canvas_contrast_low`).
6. A canvas must show something and move: a canvas that stays empty is `canvas_blank`, and one that never changes during the scene is `canvas_static` (a warning). Canvas scenes always get a visual review of their key frames.

### Budgets

The context gives the limits for this scene: `maxLibrariesPerScene` (libraries besides `gsap`), `maxComponentsPerScene` and `sceneWeightBudget`, this scene's share of the video's render-cost budget. A scene weighs the sum of the weights of `gsap`, its libraries and its components, and at least 1. Going over a limit is `library_budget_exceeded`.

### Libraries

@runtime-libraries

### Components

@runtime-components

### Validation issue codes of runtime@1.2

`nondeterministic_loop`, `scene_too_heavy`, `shader_timeout`, `webgl_unavailable`, `library_unknown`, `library_integrity`, `library_undeclared`, `canvas_blank`, `canvas_static`, `canvas_contrast_low`, plus every code above.
