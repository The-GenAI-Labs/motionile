# Motionile runtime@1.2 for external authors

runtime@1.2 extends runtime@1. Everything in the runtime@1 contract still applies: the scene section, the `ctx` fields, the canvas sizes, the safe insets, the tokens and every check. On top of it a scene may load bundled libraries from a fixed registry and mount ready-made components. Send a `scene-module@2` object to use them; a `scene-module@1` object keeps working exactly as before. One `scene-module@2` in a submission makes Motionile assemble the whole page with runtime@1.2, and `scene-module@1` objects in that page stay GSAP-only.

## The scene-module@2 object

`{ "version": 2, "sceneId", "builder", "css", "assets", "libraries", "components" }`

- `libraries` names the registry libraries the scene relies on, without repeats. GSAP is part of every page and does not need to be named. The registry list with versions, licences, weights and the members each library bans is in `library_registry`.
- `components` holds at most six `{ "id", "name", "props" }` entries. The `id` is your handle (lowercase letters, digits and hyphens, starting with a letter, at most 32 characters, unique in the scene), `name` is an entry of `component_catalog` and `props` must satisfy that entry's JSON Schema. Name every library the component needs in `libraries` too.
- Mount a declared component in the builder with `ctx.use("<id>")`, passing the id as a literal string. You get `{ id, name, element, timeline }` back; the element already sits inside the safe area and its timeline starts with the scene. Mount each id once.
- Props that time a reveal take a spoken word as `{ "word": <index> }` or `{ "text": "<word>", "occurrence": 1 }`, or a moment as `{ "seconds": <time> }`.

## Library helpers

Each helper exists only while the builder runs and only for a library you listed. Pass it a function that draws the frame for a given scene time in milliseconds; Motionile calls it for every captured frame, in any order, so the function must derive the whole picture from that time and from values fixed when the builder ran.

- `ctx.three(options, update)` (library `three`): a WebGL canvas behind the scene with `THREE`, `scene`, `camera` and `renderer`; `update(timeMs, api)` positions the objects.
- `ctx.pixi(setup, update, options)` (library `pixi`): a PixiJS application; `setup(app)` adds display objects once and `update(timeMs, app)` moves them.
- `ctx.canvas(draw, options)` (library `canvas2d`): a 2D canvas that is cleared before each `draw(context, timeMs, info)` call.
- `ctx.anime(factory)` (library `anime`): `factory(anime)` must return a paused Anime.js timeline, which Motionile seeks.
- `ctx.katex(tex, { displayMode })` (library `katex`): an element with typeset mathematics, animated with GSAP like any other element.
- `ctx.rough(svgElement, seed)` (library `rough`): a Rough.js drawer for an SVG element with a fixed seed.
- `ctx.random(seed)` and `ctx.noise(seed)` (the second with library `noise`): repeatable random numbers and simplex noise.
- `ctx.library("<name>")` returns the global of a listed library, for example `d3`, which is meant for layout: scales, shapes, hierarchies, projections and array helpers.

Curated Lottie animations, 3D models and textures (`ctx.lottie`, the model and texture loaders of `ctx.three` and the asset props of some components) take slugs from Motionile's curated asset library, which external authors cannot browse in this release. A scene that names a slug the server does not know fails with `asset_unknown`, so build those visuals another way.

## Rules for library scenes

- Never start a loop. Animation frames, timers, tickers and library main loops do not run while Motionile renders, and trying to start one fails the render with `nondeterministic_loop`.
- No other randomness than `ctx.random` and `ctx.noise`, and no clock.
- No offscreen canvases, image bitmaps, blobs, object URLs, worklets or direct `getContext` calls, and no loader that would fetch a file.
- Motionile measures 3D and particle scenes on every frame. The limits are 400 draw calls, one and a half million triangles, 256 MiB of texture memory and 20,000 PixiJS display objects; crossing one fails with `scene_too_heavy`. A frame that runs too long fails with `shader_timeout`.
- Keep text in HTML above canvases. Text over a canvas is checked against the pixels drawn behind it (`canvas_contrast_low`), an empty canvas fails (`canvas_blank`) and a canvas that never changes is reported (`canvas_static`, a warning).

## Budgets

- At most 3 libraries besides GSAP per scene and at most 6 components.
- Every library and component carries a render-cost weight, listed in the registry and the catalog. A scene weighs GSAP plus its libraries plus its components, at least 1; the whole video may weigh at most 60 by default. The validation report names the budget that was exceeded.
- All loaded library files together stay under 6 MiB.

## Additional codes

Static checks: `library_unknown`, `library_undeclared`, `library_banned_api`, `library_budget_exceeded`, `library_seed_required`, `component_unknown` and `component_props_invalid`. Rendering: `nondeterministic_loop`, `scene_too_heavy`, `shader_timeout`, `webgl_unavailable`, `library_integrity`, `canvas_blank`, `canvas_static` and `canvas_contrast_low`. A `scene-module@2` sent while runtime@1.2 is switched off on the server is reported as `runtime_unavailable`.
