---
name: library-selection
description: How to choose between HTML with GSAP, runtime components and the bundled libraries for one runtime@1.2 scene, within the scene and video budgets.
metadata:
  layer: system
---

# Library selection

Use this guide whenever the context says `runtimeVersion: 1.2`. It decides which tool draws the scene. The style, visual and domain skills decide how it looks and what it says.

## Decide in this order

1. Read the narration, the visual brief and the on-screen text. Name the one idea the viewer must see.
2. Ask whether HTML, CSS, inline SVG and GSAP show that idea clearly. Text, cards, lists, labeled boxes, arrows, flows, comparisons and most diagrams are clearest this way, and they are the lightest option. Choose this unless the idea needs something below.
3. Otherwise pick from the table. Use a component when one fits, raw library code through the ctx helpers only when no component shows the idea.
4. Check the budgets in the context before you commit, and drop to the lighter option when two give the same clarity.

| The scene needs                                                    | Use                                                                              | Libraries to declare                      |
| ------------------------------------------------------------------ | -------------------------------------------------------------------------------- | ----------------------------------------- |
| A 3D device, product, globe, object with depth or a camera move    | `deviceMockup3D`, `globe3D`, `text3D`, `isometricStack`, or `ctx.three`          | `three`                                   |
| An animated icon or a small illustration                           | `lottieIcon`, or `ctx.lottie` with a curated slug                                | `lottie`                                  |
| A chart, a graph of values or a table                              | `barChart`, `lineChart`, `donutChart`, `counter`, `table`, `timeline`            | `d3` for the charts, as the catalog lists |
| An equation or a formula                                           | `equation`, or `ctx.katex`                                                       | `katex`                                   |
| A function plot                                                    | `graphPlot`                                                                      | as the catalog lists                      |
| Particles, sparks, a flowing field or many moving dots             | `particles3D`, or `ctx.pixi`                                                     | `three` or `pixi`                         |
| A hand-drawn, whiteboard or sketch look                            | `sketchify`, or `ctx.rough`                                                      | `rough`                                   |
| A generative pattern, texture or organic motion                    | `ctx.canvas` with `ctx.noise`                                                    | `canvas2d`, `noise`                       |
| Code, a terminal, a flow, an architecture or a sequence diagram    | `codeBlock`, `terminal`, `flowDiagram`, `architectureDiagram`, `sequenceDiagram` | as the catalog lists                      |
| A title, a lower third, a quote, a split screen, a grid, a callout | the layout and text components, or HTML and GSAP                                 | none                                      |
| Everything else                                                    | HTML, CSS, SVG and GSAP                                                          | none                                      |

The catalog in the runtime reference is the source of truth for component names, their libraries and their props. When this table and the catalog disagree, follow the catalog.

## Visual brief hints

The planner may hint at a technique: "a rotating 3D laptop", "the bars grow", "a hand-drawn diagram", "sparks fly". A hint names what the viewer should see, not a library. Honor it when a component or library shows it within the budgets. When it does not fit, build the same idea in 2D with HTML, SVG and GSAP and keep the reveal order of the brief.

## Budgets

- `maxLibrariesPerScene` counts the libraries in `libraries` other than `gsap`. Most scenes need zero or one; two is common for 3D with noise; three is the ceiling.
- `maxComponentsPerScene` counts the entries in `components`. One focal component per scene is usually right; add a second only when the narration compares two things.
- `sceneWeightBudget` is this scene's share of the video. A scene weighs `gsap` (1) plus its libraries plus its components. `three` (6) and `pixi` (4) are heavy; `d3`, `katex`, `rough`, `noise` and `anime` are light. Spend weight on the scenes where depth or particles carry the meaning, never on decoration.
- When the budget is short, prefer in this order: HTML and GSAP, a light component, a light library, a heavy component, a heavy library.

## Components before raw code

- A component is validated before rendering, follows the brand tokens and the safe area, and adapts to every aspect. Raw library code does none of that for you.
- Declare it in `components` with an id, mount it with `ctx.use("id")`, and add your own heading or labels around it with HTML.
- Write props exactly to the schema in the catalog. Use word references (`{ "word": 4 }` or `{ "text": "latency", "occurrence": 1 }`) to time reveals to the narration.
- Raw library code is right for a picture no component draws: a custom 3D object, a particle field shaped like the idea, a generative pattern.

## Determinism

Every library frame is a pure function of the scene time. No library loop, ticker, timer, clock or `Math.random`; use the update argument, `ctx.random` and `ctx.noise`. Curated slugs come only from `runtimeAssets`. Text belongs in the DOM above any canvas, on a solid card when the canvas moves behind it.

## Pitfalls

- Declaring a library the scene never uses costs weight and bytes: declare only what the builder or a component needs.
- Declaring a component without calling `ctx.use` with its id leaves it unmounted; calling `ctx.use` with an undeclared id fails.
- 3D for flat information (a list, a sentence, a table) hurts legibility. Use 3D when depth or rotation is the point.
- Particles behind text lower contrast. Keep particle density low near text and put text on a card.
- A chart component already animates its values; do not add a second tween to the same bars.
