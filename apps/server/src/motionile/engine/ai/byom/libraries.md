# Picking a library or component

Start from plain HTML, CSS, SVG and GSAP: they handle text, cards, lists, diagrams and most movement, and they cost the least. Reach for the registry only when a scene shows something they cannot.

| What the scene shows                                              | Good choice                                                                      |
| ----------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| A product, phone, laptop, globe or anything with real depth       | a 3D component, or `three` through `ctx.three`                                   |
| A small animated icon or illustration                             | `lottieIcon` (needs a curated slug)                                              |
| Bars, lines, shares of a whole, counters, tables, dated events    | the data components, laid out with `d3`                                          |
| A formula with fractions, roots or sums                           | `equation`, or `katex` through `ctx.katex`                                       |
| A plotted function                                                | `graphPlot`                                                                      |
| Many moving dots, sparks or a flowing stream                      | `particles3D`, or `pixi` through `ctx.pixi`                                      |
| A whiteboard or hand-drawn feel                                   | `sketchify`, or `rough` through `ctx.rough`                                      |
| Organic textures and patterns                                     | `canvas2d` with `noise`                                                          |
| Code, a terminal session, flows, architectures, message sequences | `codeBlock`, `terminal`, `flowDiagram`, `architectureDiagram`, `sequenceDiagram` |
| Titles, quotes, lower thirds, split screens, grids, callouts      | the text and layout components, or HTML with GSAP                                |

- A component validates its props, follows the brand colours and fonts and lays itself out for every aspect, so prefer it to hand-written library code.
- Choose the lighter option when two would look equally clear, and save heavy libraries for the scenes where depth or particles carry the explanation.
- Declare only the libraries a scene really uses.
