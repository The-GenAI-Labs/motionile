---
description: Add a library (or a new library version) to the render runtime registry through the full verification, build, adapter, test, eval and docs process
argument-hint: <npm package> [<version>] <what scenes need it for>
---

Add the runtime library for: $ARGUMENTS

1. Read `.claude/skills/runtime-library/SKILL.md`, `docs/render-libraries.md`, `docs/render.md` section 5b, ADRs 0076, 0077 and 0080 and the threat model rows R-10 to R-15.
2. Check that no registry library or runtime component already covers the need (`docs/render-libraries.md`, `docs/render-components.md`). If one does, stop and say so.
3. Verify against the npm registry, the published tarball and the official licence page, and record with sources and dates: the version (latest stable, at least two weeks old), the tarball `sha512-` integrity, the licence, the browser build or the need for an esbuild IIFE, every global, every loop and time source and how to switch it off, the exact seek call, every network, `blob:`, worker or WASM path, and WebGL needs. Stop and report to the owner if the licence is not plainly permissive or if the library cannot run without `'unsafe-eval'`, workers or network.
4. Decide where the adapter goes: the unreleased runtime's `motionile.js`, or a new runtime version when the current one is already deployed. Never edit a published runtime.
5. Write the pins into `packages/runtime-vendor/package.json` and the entry into `packages/runtime-vendor/libraries.mjs`, then ask the orchestrator for the install. Build, run `pnpm run vendor:check`, build again to prove the output is reproducible, and regenerate the manifests with `uv run python -m motionile.engine.render.runtime` followed by Prettier on the generated JSON.
6. Add the name to `LibraryName` and the adapter to `LibraryAdapter`, write the adapter and the `ctx` helper, map the helper in `builder_checks.LIBRARY_HELPERS` and `runtime_tables.HELPERS`, add scoped banned names and literal rules, and regenerate the manifest after every runtime edit.
7. Write the tests of the skill's steps 5 and 6: static checks, sanitizer integrity, registry hashes, an adapter case that seeks to identical frames in any order and on any page, the trap and limit cases, and a root security case for any loader.
8. Update the `library-selection` system skill and the matching visual skill, add a fake fixture and its keyword rule, add a `libraries` eval case to `evals/datasets/libraries.yaml`, and re-record the affected cassettes, `mcp` included.
9. Measure the cost weight with the method of `docs/render.md` section 16.1 when a staging host is available; until then keep a comparable library's weight and say so in the report.
10. Update `docs/render-libraries.md`, `docs/render.md`, `docs/security/licenses.md`, the threat model when a control changed, and an ADR when a decision changed. Run `pnpm exec prettier --check` on the Markdown, `pnpm verify`, and `pnpm test:integration` where Docker and Chromium are available.
11. Report the library entry (version, licence, files, sizes, globals, adapter, weight), every file changed, the test and check results, and what is unverified.
