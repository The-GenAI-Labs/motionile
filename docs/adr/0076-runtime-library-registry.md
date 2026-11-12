# 76. Runtime library registry

- Status: Accepted
- Date: 2026-11-12
- Refines: [ADR 0025](0025-narration-first-composition-contract.md), [ADR 0026](0026-render-sandbox-design.md), [ADR 0069](0069-runtime-1-1.md)

## Context

Until Phase 13.5 a scene could use only HTML, CSS, SVG, GSAP and the `runtime@1.1` helpers. Explainers about 3D products, charts, equations, icons, particles and hand-drawn diagrams need other animation tools, and each brings its own loop, its own randomness and its own way of loading files. The render sandbox fulfils only the virtual runtime origin and `data:` and refuses every other request, its CSP has no `'unsafe-eval'`, no `blob:` and `worker-src 'none'`, and a published runtime may never change (AGENTS.md). Library code must therefore be local, pinned, tamper-evident and limited to what the runtime can seek frame-exactly.

Facts that shaped the decision, all verified 2026-11-08 in `phase13.5-library-research` (npm registry entries, the published tarballs and the official licence pages):

- three.js 0.186.1 ships only ES modules (`build/three.module.js`, `build/three.core.js`); its add-ons exist only under `examples/jsm`. simplex-noise 4.0.3 has only ESM and CJS builds. d3 modules ship UMD files that need their dependency globals loaded first. Every other entry ships a browser IIFE or UMD file.
- PixiJS 8.22.0 generates shader and uniform code with `new Function` unless its `unsafe-eval` polyfill (`dist/packages/unsafe-eval.min.js`, same tarball, MIT) is loaded after it.
- The version rule is the latest stable release published on or before 2026-10-25, two weeks before the check. Later patches (gsap 3.15.1, three 0.187.0, every d3 module on 2026-11-03 and 2026-11-04) wait for the next review.

## Decision

- **A new runtime version.** `runtime@1.2` is served at `https://runtime.motionile.local/v1.2/` from `engine/render/runtime/v1_2`. `runtime@1` and `runtime@1.1` keep their files, manifests and goldens byte for byte. The composer writes `/v1.2/` only when a job has at least one `scene-module@2`; every other job keeps today's runtime choice.
- **The registry.** Every library allowed in a scene is one directory `engine/render/runtime/libraries/<name>@<version>/` holding `manifest.json`, its licence (`LICENSE`, or `LICENSES/<package>` for entries built from several packages) and its files under `vendor/`. The initial entries are `gsap@3.15.0` (the `runtime@1` vendor bytes, referenced and not copied), `three@0.186.1`, `lottie@5.13.0`, `anime@4.5.0`, `pixi@8.22.0`, `d3@1.0.0`, `katex@0.19.1`, `rough@4.6.6`, `noise@4.0.3` and the built-in `canvas2d@1`. Nothing outside the registry runs in a scene. The facts per library are in [`render-libraries.md`](../render-libraries.md).
- **Manifest.** `name`, `version`, `license`, `licenseUrl`, `packages[]` (npm name, version, licence and tarball SHA-512 integrity), `files[]` (served `path`, `source`, `kind`, `contentType`, `size`, SHA-384), `licenseFiles[]` (hashed licence copies), `globals`, `exposedGlobals` (the subset scene code may name), `adapter`, `capabilities` (`webgl`), `renderCostWeight`, `bannedApis`, `determinismNotes`, `verifiedOn` and `loadOrder`. The Pydantic model `LibraryManifest` in `engine/render/runtime/libraries.py` is the schema source; the committed `libraries/manifest.schema.json` (JSON Schema draft 2020-12) must equal its export, and a unit test checks it.
- **Reproducible vendoring.** The private workspace package `packages/runtime-vendor` pins every npm package and esbuild 0.28.2 exactly. `pnpm --filter @motionile/runtime-vendor run build` writes the registry: copied browser builds stay unmodified except for a trailing `sourceMappingURL` line, and the three.js, d3 and noise IIFEs are built by esbuild with fixed options and a resolver that maps every bare import to a pinned direct dependency, so transitive drift fails the build. `pnpm run vendor:check` rebuilds in memory, fails on any differing, missing or unexpected byte, and checks that the lockfile integrity of every pinned package equals the recorded tarball SHA-512.
- **Integrity at three points.** `load_library_registry()` re-hashes every file and licence copy by SHA-384 and size and raises `runtime_bundle_invalid` on a mismatch; the `runtime@1.2` manifest pins every library manifest by SHA-256. The composer writes each library tag with `integrity="sha384-…"` and `crossorigin="anonymous"`. The sanitizer refuses a `/v1.2/libraries/` URL that is not a registry file (`library_unknown`) and an integrity attribute that differs from the registry (`library_integrity`).
- **Serving.** Library files are served at `/v1.2/libraries/<name>@<version>/<path>` (without `vendor/`) with the headers of every runtime file, and the public index at `/v1.2/libraries/index.json`. A request for any other path under `/v1.2/libraries/` answers 404 and records the violation `library_unknown`, which fails the render with `network_violation`.
- **No `'unsafe-eval'`.** The CSP stays unchanged. PixiJS loads its `unsafe-eval` polyfill right after `pixi.min.js`, and the runtime replaces `PIXI.ParticleBuffer.prototype.generateParticleUpdate` with the polyfill's version, because the polyfill patches only its own copy of that class.
- **Budgets.** At most `RENDER_MAX_LIBRARIES_PER_SCENE` (3) libraries per scene besides GSAP, a job weight of at most `render.max_job_weight` (60) and at most `RENDER_MAX_LIBRARY_BYTES` (6 MiB) of library files per composition, enforced by the static checks before composition.

## Consequences

- Upgrading a library is a new `<name>@<version>` directory, a new manifest and a review of its loop, seek and banned APIs; the old directory stays until no published runtime references it.
- The registry adds about 2.8 MB to the worker image. KaTeX's fonts count toward a composition's library bytes.
- The banned API lists, the scoped-ban names and the weights are first values from the research and the design; the benchmark and the `libraries` eval suite refine them.
- **UNVERIFIED:** that esbuild 0.28.2 writes the same bytes on Linux as on Windows, where the registry was built. If `vendor:check` reports a difference in CI, the Linux output is committed.
- Adding a library follows `.claude/skills/runtime-library/SKILL.md` and `/new-runtime-library`.
