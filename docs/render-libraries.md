# Runtime libraries

This is the reference for the library registry of `runtime@1.2` ([ADR 0076](adr/0076-runtime-library-registry.md)): every library a scene may use, with its version, licence, files, globals, time adapter, banned APIs and determinism notes. The render contract is in [`render.md`](render.md) section 5b, the components built on these libraries are in [`render-components.md`](render-components.md), and the process for adding a library is `.claude/skills/runtime-library/SKILL.md`.

Every fact below comes from the committed manifests (`apps/server/src/motionile/engine/render/runtime/libraries/<name>@<version>/manifest.json`) and from the Phase 13.5 library research, which checked each npm registry entry, each published tarball and each official licence page on **2026-11-08**. The version rule was the latest stable release published on or before 2026-10-25, two weeks before the check.

## 1. Summary

| Entry           | npm packages                                            | Published  | Licence                         | Served bytes | Load order | Weight | Adapter    | Capabilities | Exposed globals | ctx helper                   |
| --------------- | ------------------------------------------------------- | ---------- | ------------------------------- | -----------: | ---------: | -----: | ---------- | ------------ | --------------- | ---------------------------- |
| `gsap@3.15.0`   | `gsap` 3.15.0                                           | 2026-04-13 | GSAP Standard No Charge License |       72,927 |          0 |      1 | none       | none         | `gsap`          | `ctx.timeline`               |
| `d3@1.0.0`      | six `d3-*` modules and their dependencies (section 3.2) | 2021-2026  | ISC                             |      153,903 |         10 |      1 | none       | none         | `d3`            | `ctx.library("d3")`          |
| `noise@4.0.3`   | `simplex-noise` 4.0.3, `alea` 1.0.1                     | 2024-07-26 | MIT                             |        3,937 |         20 |      1 | none       | none         | none            | `ctx.noise(seed)`            |
| `rough@4.6.6`   | `roughjs` 4.6.6                                         | 2023-11-20 | MIT                             |       27,762 |         30 |      1 | none       | none         | `rough`         | `ctx.rough(svg, seed)`       |
| `katex@0.19.1`  | `katex` 0.19.1                                          | 2026-10-23 | MIT AND OFL-1.1                 |      555,532 |         40 |      1 | none       | none         | `katex`         | `ctx.katex(tex, options)`    |
| `anime@4.5.0`   | `animejs` 4.5.0                                         | 2026-06-22 | MIT                             |      118,043 |         50 |      1 | `anime`    | none         | `anime`         | `ctx.anime(factory)`         |
| `lottie@5.13.0` | `lottie-web` 5.13.0                                     | 2025-05-21 | MIT                             |      168,394 |         60 |      2 | `lottie`   | none         | none            | `ctx.lottie(slug, options)`  |
| `pixi@8.22.0`   | `pixi.js` 8.22.0                                        | 2026-10-01 | MIT                             |      856,333 |         70 |      4 | `pixi`     | `webgl`      | `PIXI`          | `ctx.pixi(setup, update)`    |
| `three@0.186.1` | `three` 0.186.1                                         | 2026-09-24 | MIT                             |      799,741 |         80 |      6 | `three`    | `webgl`      | `THREE`         | `ctx.three(options, update)` |
| `canvas2d@1`    | none (built into the browser)                           | n/a        | Built-in                        |            0 |         90 |      2 | `canvas2d` | none         | none            | `ctx.canvas(draw)`           |

All entries were verified on 2026-11-08. The served bytes of the nine vendored entries total 2,756,572; `gsap@3.15.0` serves the `runtime@1` vendor file byte for byte, so the registry adds 2,683,645 new bytes to the worker image. The weights are the design's initial values (relative cost of one second at 1080p, GSAP = 1); [`render.md`](render.md) section 16 describes how the benchmark refines them.

## 2. Rules for every library

- **Layout.** `libraries/<name>@<version>/` holds `manifest.json`, the licence (`LICENSE`, or `LICENSES/<package>` when the entry is built from several packages) and the files under `vendor/`. Files are served at `https://runtime.motionile.local/v1.2/libraries/<name>@<version>/<path>`, without the `vendor/` segment, and the public index at `/v1.2/libraries/index.json`. Any other path under `/v1.2/libraries/` answers 404 and records the violation `library_unknown`.
- **Integrity.** Each file is pinned by SHA-384 in its manifest, and each licence copy too. The registry re-hashes everything when it loads (`runtime_bundle_invalid` on a mismatch); the composer writes `integrity="sha384-<value>" crossorigin="anonymous"` on every library tag; the sanitizer refuses a library URL outside the registry (`library_unknown`) or with another integrity value (`library_integrity`).
- **Load order.** `base.css`, library stylesheets, `motionile.js`, library scripts in `loadOrder` (GSAP always first), component scripts, then the inline `Motionile.composition`. `motionile.js` must come before every library so its traps are in place when a library wakes up.
- **Building.** `packages/runtime-vendor` pins every package below and esbuild 0.28.2. `pnpm --filter @motionile/runtime-vendor run build` writes the registry; `pnpm run vendor:check` rebuilds it in memory and fails on any differing byte or lockfile integrity. Copied browser builds are unmodified except that a trailing `//# sourceMappingURL=` line is removed (only `pixi.min.js` and `unsafe-eval.min.js` had one).
- **Globals.** `globals` lists every global the files define; `exposedGlobals` is the subset a scene may name, and only while it declares the library. A scene that names another library's global fails with `library_undeclared`; naming a hidden global (`lottie`, `bodymovin`, `MotionileNoise`) fails with `builder_forbidden_syntax`.
- **Banned APIs.** While a library is declared, the static checks refuse its `bannedApis` as member names, computed literals and destructured names (`library_banned_api`). These names are banned only when the expression starts at the library's own global, because they are common words: `alea`, `engine`, `interval`, `load`, `loadAsync`, `now`, `play`, `random`, `restart`, `resume`, `shuffle`, `start`, `timeout`, `timer`, `transition`, `trust`, `update`, `xr`. Timers, `requestAnimationFrame`, `Date`, `performance`, `Worker`, `OffscreenCanvas`, `createImageBitmap`, `Blob`, `URL` and `getContext` stay forbidden in every `scene-module@2`.
- **Determinism.** No library runs its own loop in render mode; each is driven from the master timeline ([ADR 0077](adr/0077-one-master-clock-and-loop-traps.md)). A loop that starts anyway fails the render with `nondeterministic_loop`.

## 3. Libraries

### 3.1 `gsap@3.15.0`

- **Licence.** GSAP Standard "No Charge" License, https://gsap.com/standard-license (effective 2025-04-30, last modified 2025-05-30, Webflow). It permits use on any website, web application or digital interface and says AI-generated GSAP code is not a Prohibited Use. Its Prohibited Uses cover tools that let users build visual animations without code in competition with Webflow's visual animation builder; Motionile generates videos from text and has no visual animation builder. A future visual timeline or scene editor needs a legal review. The licence banner stays in the file.
- **Package.** `gsap` 3.15.0, tarball `sha512-dMW4CWBTUK1AEEDeZc1g4xpPGIrSf9fJF960qbTZmN/QwZIWY5wgliS6JWl9/25fpTGJrMRtSjGtOmPnfjZB+A==`. 3.15.1 (2026-11-04) was too new.
- **File.** `gsap.min.js`, 72,927 bytes, SHA-384 `XmJ9SoHtVOHoQUcKvFAzVXwdkKo1Ie3bhmSoIAkcdsHGaIrVJIkmozyq0FJeb/Ly`, sourced from `runtime/v1/vendor/gsap/gsap.min.js` (the build checks that it equals the npm file). Licence copy: `v1/vendor/gsap/LICENSE.md`. No plugin is loaded in `runtime@1.2`.
- **Globals.** `gsap`, `gsapVersions`, `TweenLite`, `TweenMax`, `TimelineLite`, `TimelineMax`, `CSSPlugin`; exposed: `gsap`.
- **Adapter.** None: the paused master timeline is the clock, and the sandbox seeks it on every frame.
- **Banned APIs.** `delayedCall`, `exportRoot`, `globalTimeline`, `ticker`, `updateRoot`.
- **Determinism.** Already handled since Phase 8: paused timelines, seek by time, no callbacks that start animations.

### 3.2 `d3@1.0.0`

- **Licence.** ISC for every module, https://opensource.org/license/isc-license-txt (`LICENSES/<package>` holds each package's file).
- **Packages** (all ISC; `1.0.0` is Motionile's own entry version):

  | Package          | Version | Tarball integrity                                                                                 |
  | ---------------- | ------- | ------------------------------------------------------------------------------------------------- |
  | `d3-array`       | 3.2.4   | `sha512-tdQAmyA18i4J7wprpYq8ClcxZy3SC31QMeByyCFyRt7BVHdREQZ5lpzoe5mFEYZUWe+oq8HBvk9JjpibyEV4Jg==` |
  | `d3-color`       | 3.1.0   | `sha512-zg/chbXyeBtMQ1LbD/WSoW2DpC3I0mpmPdW+ynRTj/x2DAWYrIY7qeZIHidozwV24m4iavr15lNwIwLxRmOxhA==` |
  | `d3-format`      | 3.1.2   | `sha512-AJDdYOdnyRDV5b6ArilzCPPwc1ejkHcoyFarqlPqT7zRYjhavcT3uSrqcMvsgh2CgoPbK3RCwyHaVyxYcP2Arg==` |
  | `d3-geo`         | 3.1.1   | `sha512-637ln3gXKXOwhalDzinUgY83KzNWZRKbYubaG+fGVuc/dxO64RRljtCTnf5ecMyE1RIdtqpkVcq0IbtU2S8j2Q==` |
  | `d3-hierarchy`   | 3.1.2   | `sha512-FX/9frcub54beBdugHjDCdikxThEqjnR93Qt7PvQTOHxyiNCAlvMrHhclk3cD5VeAaq9fxmfRp+CnWw9rEMBuA==` |
  | `d3-interpolate` | 3.0.1   | `sha512-3bYs1rOD33uo8aqJfKP3JWPAibgw8Zm2+L9vBKEHJ2Rg+viTR7o5Mmv5mZcieN+FRYaAOWX5SJATX6k1PWz72g==` |
  | `d3-path`        | 3.1.0   | `sha512-p3KP5HCf/bvjBSSKuXid6Zqijx7wIfNW+J/maPs+iwR35at5JCbLUT0LzF1cnjbCHWhqzQTIN2Jpe8pRebIEFQ==` |
  | `d3-scale`       | 4.0.2   | `sha512-GZW464g1SH7ag3Y7hXjf8RoUuAFIqklOAq3MRl4OaWabTFJY9PN/E1YklhXLh+OQ3fM9yS2nOkCoS+WLZ6kvxQ==` |
  | `d3-shape`       | 3.2.0   | `sha512-SaLBuwGm3MOViRq2ABk3eLoxwZELpH6zhl3FbAoJ7Vm1gofKx6El1Ib5z23NUEhF9AsGl7y+dzLe5Cw2AArGTA==` |
  | `d3-time`        | 3.1.0   | `sha512-VqKjzBLejbSMT4IgbmVgDjpkYrNWUYJnbCGo874u7MMKIWsILRX+OpX/gTk8MqjpT1A/c6HY2dCA77ZN0lkQ2Q==` |
  | `d3-time-format` | 4.1.0   | `sha512-dJxPBlzC7NugB2PDLwo9Q8JiTR3M3e4/XANkreKSUxF8vvXKqm1Yfq4Q5dl8budlunRVlUUaDUgFt7eA8D6NLg==` |
  | `internmap`      | 2.0.3   | `sha512-5Hh7Y1wQbvY5ooGgPbDaL5iYLAPzMTUrjMulskHLH6wnv/A+1q5rgEaiuqEjB+oxGXIVZs1FF+R/KPN3ZSQYYg==` |

  Every d3 module got a patch release on 2026-11-03 or 2026-11-04; those wait for the next review.

- **File.** `d3.min.js`, 153,903 bytes, SHA-384 `dYRBoeV8EwuY+qc4u9n8BvjCfJea6L8Jr0xxRL/SK007JJE7i/655rZPLVNnorG/`: an esbuild IIFE of d3-array, d3-interpolate, d3-scale, d3-shape, d3-hierarchy and d3-geo only. `d3-timer`, `d3-transition` and `d3-selection` are not bundled.
- **Globals.** `d3`; exposed: `d3`.
- **Adapter.** None. D3 computes layout (scales, shapes, hierarchies, projections) once in `build`; the result is animated with GSAP on the scene timeline.
- **Banned APIs.** `interval`, `now`, `shuffle`, `timeout`, `timer`, `transition`.
- **Determinism.** `d3.shuffle` uses `Math.random`. Chromium runs with `TZ=UTC`, so time scales are stable; `d3.hierarchy` pack layouts use an internal seeded generator.

### 3.3 `noise@4.0.3`

- **Licence.** MIT, https://opensource.org/license/mit.
- **Packages.** `simplex-noise` 4.0.3 (published 2024-07-26), tarball `sha512-qSE2I4AngLQG7BXqoZj51jokT4WUXe8mOBrvfOXpci8+6Yu44+/dD5zqDpOx3Ux792eamTd2lLcI8jqFntk/lg==`; `alea` 1.0.1 (2021-09-07), tarball `sha512-QU+wv+ziDXaMxRdsQg/aH7sVfWdhKps5YP97IIwFkHCsbDZA3k87JXoZ5/iuemf4ntytzIWeScrRpae8+lDrXA==`.
- **File.** `noise.min.js`, 3,937 bytes, SHA-384 `7R6I5mlvbn8MQmEOFTHQe5I4H27FiWL7GK/oEnCDE4qbDXJQOoHF+DGF3e38tB0l`: an esbuild IIFE (simplex-noise ships only ESM and CJS) that defines `MotionileNoise = { alea, createNoise2D, createNoise3D }`.
- **Globals.** `MotionileNoise`; exposed: none.
- **Adapter.** None. `ctx.noise(seed?)` returns `{ noise2D, noise3D }`, each built from a fresh `alea("<compositionSeed>:<seed>")`, so noise is a pure function of its inputs and the composition seed.
- **Banned APIs.** `alea`, `createNoise2D`, `createNoise3D`, `createNoise4D`.
- **Determinism.** `createNoise*()` without an argument falls back to `Math.random`, so scene code reaches noise only through `ctx.noise`.

### 3.4 `rough@4.6.6`

- **Licence.** MIT, https://opensource.org/license/mit.
- **Package.** `roughjs` 4.6.6 (2023-11-20), tarball `sha512-ZUz/69+SYpFN/g/lUlo2FXcIjRkSu3nDarreVdGGndHEBJ6cXPdKguS8JGxwj5HA5xIbVKSmLgr5b3AWxtRfvQ==`.
- **File.** `rough.js`, 27,762 bytes, SHA-384 `1NLkwxMO2sOqcq7rQkFBhIAUJtbt8ziLxhVKVgKfFGMEU8pF+GEq5LVogviveup6`: the package's own `bundled/rough.js` IIFE, unmodified.
- **Globals.** `rough`; exposed: `rough`.
- **Adapter.** None. `ctx.rough(svgElement, seed?)` returns `rough.svg(svg, { options: { seed } })` with a non-zero seed in `[1, 2^31 - 1]` derived from the composition seed. Draw-on effects animate stroke dashes with GSAP.
- **Banned APIs.** `newSeed`. The static checks also require `{ options: { seed: <non-zero> } }` on direct `rough.svg`, `rough.canvas` and `rough.generator` calls and refuse any `seed: 0` literal (`library_seed_required`).
- **Determinism.** Without a seed, or with seed 0, Rough.js falls back to `Math.random`; fills derive `seed + 1`.

### 3.5 `katex@0.19.1`

- **Licence.** Code MIT ("Copyright (c) 2013-2020 Khan Academy and other contributors"); fonts SIL Open Font License 1.1, stated in each font's name table. https://github.com/KaTeX/KaTeX#license. The OFL FAQ allows fonts for video titling, and rendered frames are not subject to the OFL (FAQ 1.13, https://openfontlicense.org/ofl-faq/). The fonts ship unmodified.
- **Package.** `katex` 0.19.1 (2026-10-23), tarball `sha512-jG8uKntjSEcm2EpQOh0XturpPuuC9r3Sq5HLHdsFdWZT27E672SF19QEi+of0/YeOy15lDgRhKvr5614uRrEfA==`.
- **Files.** `katex.min.js` (script, 273,081 bytes, SHA-384 `a1WQdjRj162i159OYq041X6I4K8NenkrI09LlPmiHg0YOb7CR+wJOraXwK9abpnE`); `katex.min.css` (style, 22,659 bytes, SHA-384 `3BJYc6jswUb5sMSjMp3dbVWq4Oe6rbgdEldi+NtrnfxwzIMY6+/LmM1Lx6bmCrym`), rewritten to reference only the woff2 files by relative path, with `font-display: block`; and the 20 woff2 fonts under `fonts/` (259,792 bytes; each hash is in the manifest). The woff, ttf and other font formats of the package are not shipped.
- **Globals.** `katex`; exposed: `katex`.
- **Adapter.** None. `ctx.katex(tex, { displayMode })` renders once in `build` (at most 4,000 characters) with `{ throwOnError: false, output: "html", trust: false, strict: "warn", maxSize: 10, maxExpand: 1000 }` into a `.mo-math` element; the result is animated with GSAP. The build waits for `document.fonts.ready`.
- **Banned APIs.** `__defineFunction`, `__defineMacro`, `__defineSymbol`, `__parse`, `__renderToDomTree`, `__renderToHTMLTree`, `__setFontMetrics`, `trust`.
- **Determinism.** No timers, `Math.random`, `Date.now` or network calls in `dist/katex.js`; the output is static.

### 3.6 `anime@4.5.0`

- **Licence.** MIT, https://opensource.org/license/mit (Julian Garnier).
- **Package.** `animejs` 4.5.0 (2026-06-22), tarball `sha512-NQimYX+lz8WaXonGS9zVVoviCIAjONeJayxacUditaivYLqyXgGjFKjuyl0aUUhFKm5MriX9ty1TGovNzoJQWA==`. 5.0.0-beta.3 is a pre-release.
- **File.** `anime.umd.min.js`, 118,043 bytes, SHA-384 `InMmvD3VoYcY7hGjSC80aLb2bNNE4CzpX+Eq6FVDlmB0IKgDvmfPw4UY8L/M++iG`, unmodified.
- **Globals.** `anime`, `AnimeJS`; exposed: `anime`.
- **Adapter** `anime`. `ctx.anime(factory)` prepares the engine once (`engine.useDefaultMainLoop = false`, `engine.pauseOnDocumentHidden = false`, `engine.pause()`), calls `factory(anime)` and keeps the returned timeline paused. Each seek calls `timeline.seek(tSceneMs)` (seconds when `engine.timeUnit` is `"s"`).
- **Loop and seek.** The engine ticks on `requestAnimationFrame` and reads `Date.now` unless `useDefaultMainLoop` is false; `engine.update()` reads `Date.now`, so it is never called. `seek(time)` keeps a paused instance paused. The official docs page for `useDefaultMainLoop` returned no content when checked, so this behaviour is taken from the 4.5.0 bundle source.
- **Banned APIs.** `WAAPIAnimation`, `createAnimatable`, `createDraggable`, `createSeededRandom`, `engine`, `irregular`, `onScroll`, `play`, `random`, `randomPick`, `restart`, `resume`, `scrambleText`, `shuffle`, `update`, `waapi`.
- **Determinism.** `utils.random`, `randomPick`, `shuffle`, `irregular` easing and unseeded `stagger` randomness use `Math.random`; `createSeededRandom()` without a seed depends on call order.

### 3.7 `lottie@5.13.0`

- **Licence.** MIT, https://opensource.org/license/mit ("Copyright (c) 2015 Bodymovin").
- **Package.** `lottie-web` 5.13.0 (2025-05-21), tarball `sha512-+gfBXl6sxXMPe8tKQm7qzLnUy5DUPJPKIyRHwtpCpyUEYjHYRJC/5gjUvdkuO2c3JllrPtHXH5UJJK8LRYl5yQ==`.
- **File.** `lottie_light.min.js`, 168,394 bytes, SHA-384 `Gr3FGWSrOz4fzm9bvrWwhuQH87JMUCLlOTaHhpddbnlHHWCZPxMeQ3KUPsomzIii`: the SVG light player, which contains no expression engine (no `ExpressionManager`, no `eval(`), unmodified.
- **Globals.** `lottie`, `bodymovin`; exposed: none.
- **Adapter** `lottie`. `ctx.lottie(slug, { segment, speed, loop })` creates a `div.mo-lottie`, parses the curated asset's JSON from `window.__runtimeAssets` and calls `loadAnimation({ container, renderer: "svg", autoplay: false, loop: false, animationData })` (never `path`, which loads over XHR). Each seek calls `goToAndStop(frame, true)` with `frame = start + local × fps × speed`, wrapped when `loop` is set and otherwise clamped to `end - 1`. Embedded `data:` images are decoded as a readiness promise.
- **Banned APIs.** `goToAndPlay`, `loadAnimation`, `play`, `playSegments`, `registerAnimation`, `searchAnimations`, `setLocationHref`, `useWebWorker`. The class names `lottie` and `bodymovin` are refused in scene markup and builder code, because the player auto-registers elements with them.
- **Determinism.** The script starts `setInterval(checkReady, 100)` when it loads; the trap records it as a load-time call and it never fires. Text animators with `rn: 1` use `Math.random`, so curated assets with randomisers, expressions or text are refused at upload ([ADR 0080](adr/0080-curated-runtime-assets-only.md)).

### 3.8 `pixi@8.22.0`

- **Licence.** MIT, https://opensource.org/license/mit.
- **Package.** `pixi.js` 8.22.0 (2026-10-01), tarball `sha512-QbTANHMZ751MIjLiLSUSM8a7LNMWwMIf0KbRCqlW+SPS9hNLfSVS+cl1O2SEp9g1K/wyLzj/OJHv+1TUfiPr/w==`.
- **Files**, loaded in this order: `pixi.min.js` (840,626 bytes, SHA-384 `Dy/nZte66Nsd7QnhObShICxK95qBQEHuHCeo7doZ0FjeUSSE24HxFsKUk6DHvyRF`), the browser IIFE; `unsafe-eval.min.js` (15,707 bytes, SHA-384 `TvdziaZBs6m7vP9XAgU17H0FfAFxk2ch10L6OhkSkLU1jHa9KQDNJMNx1s510FoN`), the package's `dist/packages/unsafe-eval.min.js`. The render CSP has no `'unsafe-eval'`; the polyfill replaces PixiJS's `new Function` shader, uniform and UBO code generation with precompiled paths.
- **Globals.** `PIXI`, `unsafe_eval_js`, and the helper globals the browser build leaks (`HB`, `dS`, `fS`, `jB`, `pS`, `zB`); exposed: `PIXI`.
- **Adapter** `pixi`, capability `webgl`. `ctx.pixi(setup, update, options)` stops `Ticker.shared` and `Ticker.system` (`autoStart = false`), sets `Assets.setPreferences({ preferWorkers: false })`, replaces `PIXI.ParticleBuffer.prototype.generateParticleUpdate` with `PIXI.generateParticleUpdatePolyfill`, then calls `app.init({ canvas, width, height, autoStart: false, sharedTicker: false, preference: ["webgl"], preferWebGLVersion: 2, antialias: false, resolution: 1, autoDensity: false, preserveDrawingBuffer: true, backgroundAlpha: 0, gcActive: false, hello: false })` with every event feature off, stops `app.ticker` and calls `setup(app)`. Each seek calls `update(tSceneMs, app)` and `app.render()`. An array `preference` is used exactly as given, so a page without WebGL throws instead of falling back.
- **Limits.** After each seek, the scene graph's object count against `RENDER_MAX_PIXI_OBJECTS` and the unique texture sources' bytes against `RENDER_MAX_TEXTURE_BYTES` (`scene_too_heavy`). PixiJS 8.22 has no public draw-call counter.
- **Banned APIs.** `AnimatedSprite`, `Application`, `Assets`, `CanvasRenderer`, `DOMAdapter`, `NoiseFilter`, `Ticker`, `VideoSource`, `WebGLRenderer`, `WebGPURenderer`, `autoDetectRenderer`, `loadBasis`, `loadDDS`, `loadKTX`, `loadKTX2`, `loadTextures`, `setPreferences`, `start`, `ticker`.
- **Determinism.** `Assets` prefers Blob-URL workers by default and the compressed-texture loaders use workers; `NoiseFilter` seeds from `Math.random` without a seed; the ticker reads `performance.now`; `AnimatedSprite` and `VideoSource` subscribe to the shared ticker.

### 3.9 `three@0.186.1`

- **Licence.** MIT, https://opensource.org/license/mit ("Copyright © 2010-2026 three.js authors").
- **Package.** `three` 0.186.1 (r186, 2026-09-24), tarball `sha512-blFeqb49wRCSGUGj7gtpfnSGHy2lwDk94RhUmS1c/hTby70kvChbWpkJ4Pm1390LqzzvTmzgXKHPEafJwCb8jA==`. 0.187.0 (2026-10-30) was too new.
- **File.** `three.min.js`, 799,741 bytes, SHA-384 `Lxc8cWFf2RL0QgSftIb9ZQUSpBEaYuRUqjizJNWzW2BWId4JVi1YamXJley7HYQ/`: three.js ships only ES modules, so this is an esbuild IIFE of the core plus `GLTFLoader`, `FontLoader`, `Font`, `TextGeometry`, `EffectComposer`, `RenderPass` and `OutputPass`, attached to `THREE`.
- **Globals.** `THREE`, `__THREE__`; exposed: `THREE`.
- **Adapter** `three`, capability `webgl`. `ctx.three(options, update)` creates a stage-sized `canvas.mo-canvas` and `WebGLRenderer({ antialias: false, alpha: true, preserveDrawingBuffer: true, powerPreference: "low-power" })` with pixel ratio 1, a transparent clear and `info.autoReset = false`, plus a scene and a perspective (or stage-sized orthographic) camera. It returns `{ THREE, renderer, scene, camera, canvas, width, height, gltf, texture, mediaTexture, mixer, postprocessing }`. Each seek resets `renderer.info`, sets every mixer with `mixer.setTime(t / 1000)`, calls `update(tSceneMs, api)` and renders with `renderer.render` or `composer.render(0)`. `gltf(slug)` parses the curated GLB from `window.__runtimeAssets` with `parseAsync` and decodes embedded images with `createImageBitmap`, because GLTFLoader's default path uses `blob:` URLs and `fetch`.
- **Limits.** After each seek, `info.render.calls` against `RENDER_MAX_DRAW_CALLS`, `info.render.triangles` against `RENDER_MAX_TRIANGLES`, and the estimated bytes of the textures in use (width × height × 4, × 4/3 with mipmaps, plus composer render targets) against `RENDER_MAX_TEXTURE_BYTES` (`scene_too_heavy`).
- **Banned APIs.** `AudioListener`, `AudioLoader`, `Clock`, `CubeTextureLoader`, `FileLoader`, `ImageBitmapLoader`, `ImageLoader`, `ObjectLoader`, `PositionalAudio`, `TextureLoader`, `Timer`, `VideoTexture`, `WebGLRenderer`, `load`, `loadAsync`, `randFloat`, `randFloatSpread`, `randInt`, `seededRandom`, `setAnimationLoop`, `setDRACOLoader`, `setKTX2Loader`, `setMeshoptDecoder`, `setPixelRatio`, `xr`.
- **Determinism.** `setAnimationLoop` drives rendering through `requestAnimationFrame`; `Clock` (deprecated in r183) and `Timer` read `performance.now`; `EffectComposer.render()` without a delta reads its own `Timer`; `MathUtils.rand*` and the `.random()` helpers use `Math.random`; the Draco, KTX2 and meshopt decoders run in workers or WASM. The r187 migration notes say the renderers use `WeakRef` and `FinalizationRegistry`, so determinism is re-checked before that upgrade.

### 3.10 `canvas2d@1`

- **Licence.** None: the browser's Canvas 2D API.
- **Files.** None.
- **Adapter** `canvas2d`. `ctx.canvas(draw, options)` creates a stage-sized `canvas.mo-canvas`; each seek calls `context.reset()` and `draw(context2d, tSceneMs, { width, height, random, noise })`, where `random` is re-created per frame from a per-adapter seed and `noise` is set only when the scene declares `noise`.
- **Banned APIs.** `captureStream`, `getContext`, `toBlob`, `transferControlToOffscreen`.
- **Determinism.** Drawing is a pure function of time because the canvas is cleared before every call.

## 4. Changing the registry

- A new version is a new `<name>@<version>` directory with a new manifest; published runtime versions keep referencing their entries.
- The policy data (exposed globals, banned APIs, weights, notes, load order) lives in `packages/runtime-vendor/libraries.mjs`. After a change: build, run `vendor:check`, regenerate the manifests and the index with `python -m motionile.engine.render.runtime`, and format the generated JSON with Prettier.
- Every new library needs a manifest, an adapter or a documented reason for none, a `ctx` helper, static-check rules, a golden scene, a determinism test, an eval case, a measured weight and an update to this page. The full process is `.claude/skills/runtime-library/SKILL.md`; start it with `/new-runtime-library`.
