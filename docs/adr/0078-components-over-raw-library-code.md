# 78. Components over raw library code

- Status: Accepted
- Date: 2026-11-12
- Refines: [ADR 0069](0069-runtime-1-1.md), [ADR 0076](0076-runtime-library-registry.md)

## Context

With the registry ([ADR 0076](0076-runtime-library-registry.md)) a scene can call three.js, PixiJS, D3 or KaTeX directly. Raw library code is long, varies from scene to scene, and is hard to validate: a bar chart written against D3 and GSAP takes a few hundred lines that the model must get right in every aspect, with brand colours, safe areas, word timing and contrast. The same visuals recur across explainers, and the validator cannot see inside a canvas. Code written once and tested in every aspect is shorter to generate, more consistent and easier to check.

## Decision

- **Runtime components.** `runtime@1.2` ships 32 components in plain JavaScript, one script per group under `engine/render/runtime/v1_2/components/` (`text.js`, `layout.js`, `data.js`, `tech.js`, `math.js`, `media.js`, `three-d.js`, `style.js`). Each script is an IIFE that registers its components into `Motionile.components` before `Motionile.composition` freezes it. The groups are Text (`kineticText`, `typewriter`, `highlightWords`, `quote`), Layout (`titleCard`, `lowerThird`, `splitScreen`, `grid`, `callout`, `endCard`), Data (`barChart`, `lineChart`, `donutChart`, `counter`, `table`, `timeline`), Tech (`codeBlock`, `terminal`, `flowDiagram`, `architectureDiagram`, `sequenceDiagram`), Math (`equation`, `graphPlot`), Media (`imageFrame`, `sequencePlayer`, `lottieIcon`), 3D (`deviceMockup3D`, `globe3D`, `text3D`, `particles3D`, `isometricStack`) and Style (`sketchify`).
- **Typed props.** `components/catalog.json` lists each component's group, script, schema, description, render-cost weight, the libraries it needs, the props that name curated assets (`assetProps`), the props the composer writes (`composedProps`) and examples. `components/schemas/<name>.json` is a closed JSON Schema (draft 2020-12, every string, number and array bounded). A `scene-module@2` declares each component it uses as `{ id, name, props }`; the static checks validate props against the schema (`component_props_invalid`), refuse an unknown name (`component_unknown`), a component library the scene did not declare (`library_undeclared`) and composer-written props supplied by the scene. Every example in the catalog is validated against its schema when the catalog loads.
- **Mounting.** The builder calls `ctx.use("<id>")`; the runtime mounts the declared component into a new safe-area host in the scene and adds its returned GSAP timeline to the scene timeline at zero. Components are brand-aware (`--mo-*` tokens with the `--mo-brand-*` fallbacks), aspect-aware (`ctx.safeArea`, a `region` prop, text that shrinks no lower than `--mo-text-small`) and word-sync-aware (`at` takes `{ word }`, `{ text, occurrence }` or `{ seconds }`, resolved with `ctx.at`). They set text only through `textContent` and reach libraries only through the `ctx` helpers.
- **Compose-time work.** `codeBlock` is highlighted on the server: the composer writes its `highlighted` prop from Pygments 2.21.0 (`engine/ai/scenes/highlight.py`, token families `mo-tok-<family>` styled from brand tokens in `base.css`), so no highlighter runs in the browser.
- **Loading.** The composer loads only the group scripts a composition uses, plus `layout.js` whenever a `brand-outro` scene exists, because `Motionile.templates.endCard` in `runtime@1.2` mounts the `endCard` component. `runtime@1.1`'s template is unchanged.
- **Raw code stays allowed.** A scene may still use a declared library directly within the rules: only the exposed globals of its declared libraries, no banned API, and the `ctx` helpers for anything that needs an adapter. The `library-selection` system skill tells the model to prefer a component when one fits.
- **Weights.** A scene's weight is the weight of GSAP and its declared libraries plus the weights of its components (1 for DOM, SVG, D3, KaTeX, Lottie and Rough.js components; 2 for `globe3D`, `text3D` and `isometricStack`; 3 for `deviceMockup3D` and `particles3D`).

## Consequences

- A scene that uses a chart, an equation or a device mockup is a few lines of builder code and a props object the server can validate before anything renders.
- Every component has a golden composition per group in `tests/fixtures/compositions/v1_2/components/<group>/`, rendered in all three aspects; [`render-components.md`](../render-components.md) is generated from the catalog and schemas, and a unit test fails when it is stale.
- Each group script repeats a small helper prelude, because the composer loads groups independently.
- Component props that name curated assets or scene media are checked against the catalog only at render time (`asset_unknown`), not by the static checks.
