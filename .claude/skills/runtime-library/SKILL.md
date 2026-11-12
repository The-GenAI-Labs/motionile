---
name: runtime-library
description: The full process for adding or upgrading a library in the Motionile render runtime registry (engine/render/runtime/libraries), from verifying the version, licence, loop and seek to the pinned build, manifest, adapter, ctx helper, static checks, golden scene, determinism test, eval case, cost weight and docs. Use whenever a scene needs a library that is not in the registry, or a registry library changes version.
---

# Runtime library

Read [`docs/render-libraries.md`](../../../docs/render-libraries.md), [`docs/render.md`](../../../docs/render.md) section 5b, ADRs [0076](../../../docs/adr/0076-runtime-library-registry.md) (registry), [0077](../../../docs/adr/0077-one-master-clock-and-loop-traps.md) (one clock and traps) and [0080](../../../docs/adr/0080-curated-runtime-assets-only.md) (curated assets), and the threat model rows R-10 to R-15 first. A library is trusted vendor code that runs beside untrusted scene code, so every step below is required; skipping one is a review blocker.

## Rules

- A library must be bundled locally, seekable to any exact frame by the master clock, licensed for commercial use with its licence recorded, and covered by a manifest, an adapter (or a written reason for none), tests and an eval case.
- Never loosen the sandbox for a library: no `'unsafe-eval'`, no `blob:`, no `worker-src`, no network, no `--no-sandbox` or GPU-sandbox switch. If the library needs one of them, find its polyfill or precompiled path (PixiJS's `unsafe-eval.min.js` is the model) or reject it.
- `runtime@1`, `runtime@1.1` and every published runtime stay byte-identical. Editing `runtime/v1_2/motionile.js` is allowed only while `runtime@1.2` is unreleased; once it is deployed, a new library needs a new runtime version (`v1_3`, a copy of `v1_2`) with its own manifest, base path and goldens.
- A new version of an existing library is a new `<name>@<version>` directory; the old one stays while a published runtime references it.
- Never run `pnpm add`, `pnpm install`, `uv add` or `uv lock` from an agent; write exact pins by hand and hand the install to the orchestrator.

## 1. Research and verify

Record each fact with its source URL and the date checked, in the research notes and later in `docs/render-libraries.md`:

- **Version.** The latest stable `X.Y.Z` (no pre-release) whose npm `time[version]` is at least two weeks old (`https://registry.npmjs.org/<package>`). Note newer releases and when they become eligible.
- **Tarball.** Download `https://registry.npmjs.org/<package>/-/<package>-<version>.tgz` into an empty directory, record its `sha512-` integrity, and read the files you will ship: is there a browser IIFE or UMD build, or only ESM? Which globals does it define?
- **Licence.** The package `LICENSE` and the official licence page. MIT, ISC, BSD, Apache-2.0, OFL-1.1 (fonts, unmodified) and CC0 are acceptable; anything else, or any clause about competing products, SaaS or share-alike, goes to the owner for a legal check before work starts.
- **Loop.** Every time source: `requestAnimationFrame`, timers, `requestIdleCallback`, `Date`, `performance.now`, tickers, `MessageChannel`, `scheduler`, workers, `Math.random`. How each is switched off (an option, a stopped ticker, a banned API).
- **Seek.** The exact call that sets the library's state from a time (`setTime`, `goToAndStop(frame, true)`, `seek(ms)`, a pure `draw(t)`), its units and whether it stays paused.
- **Network and workers.** Every path that fetches, uses `blob:` URLs, creates workers or WASM, or loads fonts or textures by URL. Each must be disabled, replaced by injected bytes, or banned.
- **Software WebGL.** If the library needs WebGL, confirm it works on SwANGLE (`--use-angle=swiftshader --use-gl=angle --enable-unsafe-swiftshader`) with WebGL 2, the renderer statistics it exposes for limits, and whether it reads `devicePixelRatio`.

## 2. Pin and build

1. Add the exact devDependency pins (the library and every package its bundle imports) to `packages/runtime-vendor/package.json`.
2. In `packages/runtime-vendor/libraries.mjs` add the tarball integrity to `TARBALL_INTEGRITY`, the licence to `PACKAGE_LICENSES`, and the entry: name, version, packages, the files to copy or the esbuild entry to bundle (IIFE with a chosen global; every bare import must resolve to a pinned direct dependency), `globals`, `exposedGlobals`, `adapter`, `capabilities` (`webgl` when it needs WebGL), `renderCostWeight`, `bannedApis`, `determinismNotes`, `verifiedOn` and `loadOrder`.
3. After the orchestrator's install: `pnpm --filter @motionile/runtime-vendor run build`, then `pnpm run vendor:check` (it must report no difference and matching lockfile integrity). Build twice and diff to prove the output is reproducible.
4. Regenerate the runtime manifests, the schema and the index from `apps/server`: `uv run python -m motionile.engine.render.runtime`, then `pnpm exec prettier --write` on `runtime/v1_2/manifest.json`, `runtime/libraries/index.json` and `runtime/libraries/manifest.schema.json`.

## 3. Manifest

- `bannedApis` lists every member generated code may not use while the library is declared: its own loop starters, clocks, unseeded randomness, URL loaders, worker and WASM switches, and anything that creates a renderer the adapter should own. If a name is a common word (`load`, `play`, `update`, `now`), add it to `SCOPED_BANNED_NAMES` in `engine/ai/scenes/static_checks.py` so it is banned only on chains rooted at the library's global.
- `exposedGlobals` is the smallest set scene code needs; a library reached only through a `ctx` helper exposes nothing.
- `renderCostWeight` starts from a comparable library and is replaced by the benchmark of step 9.
- `determinismNotes` says how the loop is disabled, how it seeks, and every remaining source of nondeterminism.
- Add the name to `LibraryName` (and the adapter to `LibraryAdapter`) in `engine/render/runtime/libraries.py`, and to `CANVAS_ADAPTERS` in `engine/render/library_rules.py` when it draws on a canvas.

## 4. Adapter and ctx helper

In the unreleased runtime's `motionile.js` (see Rules):

- Add the library to the `LIBRARIES` table (`global`, `exposed`); `tests/unit/engine/render/test_runtime_v1_2_core.py` checks it against the manifests.
- Write `ctx.<helper>(...)`: it throws unless the scene declared the library and the scene is building, switches the library's loop off before anything starts it, wraps library calls that schedule work at load in the runtime's library window, and registers an adapter whose `seek(tSceneMs)` sets every piece of state from time alone and whose `ready()` resolves when the frame is drawn.
- Read data only from injected payloads (`window.__runtimeAssets`, `window.__media`); never pass a URL to the library.
- For WebGL libraries: pixel ratio 1, `preserveDrawingBuffer: true`, `antialias: false`, the canvas as `canvas.mo-canvas[data-mo-adapter]`, and per-seek checks against `window.__limits` that set `heavy`.
- Map the helper in `LIBRARY_HELPERS` (`engine/ai/scenes/builder_checks.py`) and `HELPERS` (`engine/ai/prompts/runtime_tables.py`), and add any literal-argument rule (asset slugs, seeds) to `engine/ai/scenes/library_checks.py` with its `StaticFindingCode`.
- Regenerate the manifest (step 2.4) after every runtime edit.

## 5. Static checks and sanitizer

- Unit tests in `tests/unit/engine/ai/scenes/test_library_checks.py`: the exposed global is allowed only when declared (`library_undeclared` otherwise), every banned API is refused in member, computed and destructured form (`library_banned_api`), the helper needs the declaration, and any seed or literal rule holds.
- `tests/unit/engine/render/test_sanitize_libraries.py`: the new files pass with the registry integrity and fail with another (`library_integrity`) or an unknown path (`library_unknown`).
- `tests/unit/engine/render/test_runtime_libraries.py`: hashes, licence copies, tarball integrity, pins equal manifest versions, the index holds public fields only, and tampered bytes give `runtime_bundle_invalid`.

## 6. Golden scene and determinism

- Add a case to `CASES` in `tests/integration/engine/render/test_runtime_v1_2_adapters.py` that keeps the library busy for the whole scene; it must give identical frames in any seek order and on any page. Add a `scene_too_heavy` test when the library has limits, and a `nondeterministic_loop` test in `test_runtime_v1_2_traps.py` that starts its internal loop.
- Every component built on it gets a golden under `tests/fixtures/compositions/v1_2/components/<group>/`, regenerated with `tests/component_goldens.py`, rendered in all three aspects.
- Run the existing goldens' determinism tests to prove nothing else changed.
- Add a root security case under `tests/security/api/` when the library has its own loader: an external texture, model, script or font is blocked with zero outbound requests.

## 7. AI and eval case

- Update the table in `engine/ai/skills/library/system/library-selection/SKILL.md` and write or update the matching visual skill (patterns, pitfalls, deterministic usage, two `#### Example (runtime@1.2): …` examples that pass the static checks and the sandbox).
- Add a fake fixture `tests/fixtures/llm/scene/library-<name>.json` and its keyword rule in `engine/ai/llm/fake_scenes.py`.
- Add a case to the `libraries` eval suite (`evals/datasets/libraries.yaml`): a brief that needs the library, the expected library or component set, and determinism. Re-record the affected cassettes, including `mcp` because the authoring guide lists the registry.

## 8. Threat model and licences

- Add the library to `docs/security/licenses.md` with its licence and any obligation, and to the threat model when it adds a loader, a worker path, WebGL or a polyfill.

## 9. Cost weight

Measure the weight with the method of `docs/render.md` section 16.1 (a 10-second 1080p scene on the staging `worker-render` host, median of three, divided by the GSAP-only scene), set it in `libraries.mjs`, rebuild and regenerate.

## 10. Docs

- `docs/render-libraries.md`: the summary row and a section with version, licence and URL, packages and tarball integrity, files and sizes, globals, adapter behaviour, loop and seek, banned APIs, determinism notes and the verification date.
- `docs/render.md` section 5b when a helper, a code or a setting changed; `docs/render-components.md` through `tests/component_docs.py` when components changed; a new ADR when a decision changed.
- Run `pnpm exec prettier --check` on every Markdown file, then `pnpm verify`.
