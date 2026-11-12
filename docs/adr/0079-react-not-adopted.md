# 79. React not adopted for scenes, for now

- Status: Accepted
- Date: 2026-11-12
- Refines: [ADR 0025](0025-narration-first-composition-contract.md), [ADR 0077](0077-one-master-clock-and-loop-traps.md)

## Context

Several motion-graphics tools write scenes as React components, and models write React fluently. Phase 13.5 had to decide whether scenes become React components or stay plain JavaScript builders on the registry ([ADR 0076](0076-runtime-library-registry.md)).

React does not fit the render contract as it stands:

- **Asynchronous rendering.** React schedules work and commits it later through its own scheduler. A frame is captured right after a seek and two animation frames, and `requestAnimationFrame`, timers and `requestIdleCallback` never fire in `runtime@1.2` ([ADR 0077](0077-one-master-clock-and-loop-traps.md)), so a React tree would either not update at all or update on a schedule the master clock does not own.
- **A compile step on untrusted code.** JSX must be compiled before it runs. Compiling model output on the server adds a compiler as a new parser of untrusted input, and compiling it in the page needs `'unsafe-eval'`, which the render CSP does not allow.
- **Harder validation.** The static checks parse a builder with tree-sitter and check its globals, members and literal arguments ([`ai-pipeline.md`](../ai-pipeline.md) section 3.2). Hooks, closures over props and component trees make the same checks much weaker, and the scene's DOM would be produced by a reconciler instead of the builder.
- **No need.** Every registry library and every runtime component works without React, and the components ([ADR 0078](0078-components-over-raw-library-code.md)) give the reuse and typed props that React would bring.

## Decision

- Scenes stay plain JavaScript modules: `scene-module@1` and `scene-module@2` builders that run once per page load and describe their animation on the scene timeline or through the time adapters.
- React, ReactDOM and any JSX or TSX compiler are not in the registry, and a scene that references them fails the static checks.

An optional `react@1` scene type may be added later, as a new scene-module version and a new runtime version, only when all of these hold:

1. **Compiled server-side in a sandbox.** The JSX or TSX is compiled to plain JavaScript on the server by a pinned compiler running in an isolated subprocess with no network, a CPU and memory limit and a timeout, like document parsing in `parse_worker`. The page never compiles code and the render CSP keeps refusing `'unsafe-eval'`.
2. **Flushed synchronously before each frame.** The runtime renders the tree as a pure function of the scene time and commits it synchronously inside the seek (for example `flushSync` with a time prop), so every frame is complete when `__mo_seekAdapters` resolves. No effect, transition, Suspense boundary or concurrent feature may schedule work after the seek; scheduler use outside the seek is a `nondeterministic_loop` like any other loop.
3. **The same checks as other scenes.** The compiled output passes the scene static checks (allowed globals, banned APIs, no network, storage, workers or timers), the sanitizer, the sandbox and the validator, and the React registry entry carries a manifest, an adapter, a golden scene, a determinism test and an eval case like every other library.
4. **Measured gain.** The `scenes` and `libraries` eval suites show better scores or fewer repairs with `react@1` than with components at no worse render cost.

## Consequences

- Generated scenes stay short builders the static checks understand, and the render contract keeps one clock.
- Model fluency in React is not used; the runtime components and the skills carry the reuse instead.
- Revisit this decision when the criteria above can be met and an eval shows the gain.
