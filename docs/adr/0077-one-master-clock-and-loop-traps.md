# 77. One master clock and loop traps

- Status: Accepted
- Date: 2026-11-12
- Refines: [ADR 0024](0024-deterministic-capture-through-web-animations-and-frozen-clock.md), [ADR 0076](0076-runtime-library-registry.md)

## Context

Rendering is deterministic because every frame is captured at a seeked time: the sandbox seeks the paused GSAP master timeline and every Web Animation to `t`, Playwright's clock is frozen, and `Math.random` is seeded ([ADR 0024](0024-deterministic-capture-through-web-animations-and-frozen-clock.md)). The registry libraries each have their own time source (verified 2026-11-08 in `phase13.5-library-research`):

- three.js renders through `renderer.setAnimationLoop` and its `Clock` and `Timer` read `performance.now`; `EffectComposer.render()` without a delta reads its own `Timer`.
- lottie-web runs a `requestAnimationFrame` loop while an animation plays and starts `setInterval(checkReady, 100)` when its script loads.
- Anime.js ticks its engine on `requestAnimationFrame` and reads `Date.now` unless `engine.useDefaultMainLoop` is false.
- PixiJS starts `app.ticker` unless `autoStart` is false, and its shared and system tickers start when anything subscribes.
- d3-timer and d3-transition use `requestAnimationFrame` and `performance.now`; they are not bundled.

A library loop that keeps running under a frozen clock makes a frame depend on what was captured before it, which breaks single-page versus parallel capture and the validator's determinism check.

## Decision

- **One clock.** The GSAP master timeline is the only clock. On every frame the sandbox seeks the master timeline, pauses every `document.getAnimations()` animation at `t`, seeks SVG SMIL, then calls `window.__mo_seekAdapters(t)` and `window.__mo_seekMedia(t)`, then advances the frozen clock, waits two animation frames (with the native `requestAnimationFrame` that `sandbox_init.js` captures before any page script) and takes the screenshot. `__mo_seekAdapters` exists only in `runtime@1.2`; on `runtime@1` and `runtime@1.1` pages it is undefined and the old code path runs unchanged.
- **Adapters.** `Motionile.adapt(name, instance, { seek(tSceneMs), ready() })` registers an adapter on the scene being built and throws anywhere else. Each adapter is seeked to `clamp(t - scene.startMs, 0, scene.durationMs)`, inactive scenes included, so state never depends on the path taken; an adapter whose local time equals the last time it was seeked is skipped, because a seek is a pure function of time. The sandbox awaits every `ready()` before the screenshot. The `ctx` helpers (`ctx.three`, `ctx.lottie`, `ctx.anime`, `ctx.pixi`, `ctx.canvas`) create the adapters, so generated code rarely calls `Motionile.adapt` itself.
- **Loops off in render mode.** three.js is rendered by the adapter after `update(tSceneMs)` and `AnimationMixer.setTime`, and `EffectComposer.render(0)` gets an explicit delta. Lottie loads with `autoplay: false` and seeks with `goToAndStop(frame, true)`. Anime.js runs with `useDefaultMainLoop = false`, `pauseOnDocumentHidden = false` and a paused engine, and its timeline is seeked. PixiJS starts with `autoStart: false`, `sharedTicker: false`, stopped shared and system tickers, garbage collection off and workers off, and is rendered by the adapter. Canvas 2D calls a pure `draw(context, tSceneMs, helpers)` on each seek. D3, KaTeX and Rough.js have no loop; their output is animated by GSAP.
- **Traps.** `motionile.js` 1.2 replaces `requestAnimationFrame`, `setTimeout`, `setInterval` and `requestIdleCallback` with non-writable stubs that return an ID and never fire, and makes their cancel functions no-ops; `queueMicrotask` is left alone. A call before `Motionile.composition` runs is counted as `load` (GSAP's wake and lottie's auto-search interval), a call inside a runtime-owned library call is counted as `library`, and any other call is a loop violation `{ api, phase, scene, adapter }` that fails the render with `nondeterministic_loop`. `Date`, `Date.now` and `performance.now` return the composition time of the last seek. `motionile.js` must load before every library script; `Motionile.composition` throws when a library global already exists, and it throws when a trap cannot be installed.
- **Static checks first.** The static checks forbid timers, `requestAnimationFrame`, `Date` and `performance` in every scene module, and the registry's banned APIs (for example `setAnimationLoop`, `Clock`, `Timer`, `ticker`, `engine.update`, `d3.timer`) while the library is declared. The traps catch what the static checks cannot see, such as a loop started inside library code.
- **Limits per seek.** After each seek the three.js adapter compares draw calls, triangles and estimated texture bytes, and the PixiJS adapter its object count and texture bytes, with the limits the sandbox injects (`RENDER_MAX_DRAW_CALLS`, `RENDER_MAX_TRIANGLES`, `RENDER_MAX_TEXTURE_BYTES`, `RENDER_MAX_PIXI_OBJECTS`). The first breach fails the render with `scene_too_heavy`. A frame or step that exceeds `RENDER_FRAME_TIMEOUT_SECONDS` on a WebGL page fails with `shader_timeout`.

## Consequences

- A library loop that starts anyway never advances, and the render fails with a clear code instead of producing frames that differ between captures.
- `MessageChannel.postMessage` and `scheduler.postTask` are not trapped. Scene code cannot reach them because the static checks allow neither global, and three.js uses `scheduler.yield` only in `compileAsync`, which the adapter does not call.
- A loop scheduled while the sandbox waits for the two settle frames is detected at the next seek; the last frame of a page is not checked again.
- **Open:** partial raster in headless Chromium can change a few anti-aliased pixels depending on the frame captured before (Phase 13.5 component finding); a fresh page's first frame is a full raster, so parallel capture and single-page capture can differ by a few levels at chunk starts for every runtime version. Appending `--disable-partial-raster` removed most of these differences when tried (a few remained between fresh and continued pages for the `tech` and `three-d` component goldens). Adding it changes the launch arguments of every composition and is an owner decision; until then, a staging check that a video renders frame-identically twice is reliable with `RENDER_PARALLEL_PAGES=1`. Components avoid the pattern meanwhile ([`render-components.md`](../render-components.md)).
