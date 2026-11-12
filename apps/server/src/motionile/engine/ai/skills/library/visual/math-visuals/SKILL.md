---
name: math-visuals
description: Typeset mathematics for runtime@1.2 with KaTeX - equations, fractions, roots, sums, matrices and step-by-step derivations revealed line by line, plus function plots laid out with D3. Prefer the equation and graphPlot components; call ctx.katex directly for derivations no component lays out. For simple formulas without runtime@1.2 use math-equation.
metadata:
  layer: visual
---

# Math visuals

In examples the scene root class is `.mo-s-demo`; replace `demo` with the real scene id. Everything here needs `runtimeVersion: 1.2`; `ctx.katex` needs `katex` in `libraries`.

## When to use

The narration states a formula that needs real typesetting (fractions, roots, sums, integrals, subscripts, matrices), walks through a derivation, or relates a formula to the curve it describes.

## Structure

1. The formula, or the first line of the derivation, appears on its cue.
2. Each later step appears below the previous one on the word that introduces it ("so", "therefore", "which gives"); the previous step dims.
3. The final result is highlighted with a card or the accent colour and holds for the last 0.6 s.

## Do

- Typeset each line once with `ctx.katex(tex, { displayMode: true })`, wrap it in your own element and animate that wrapper with GSAP: fade and rise for a new line, opacity down to about 0.7 for earlier lines, a card class on the result from the start.
- Write TeX the bundled KaTeX supports without trust: `\frac`, `\sqrt`, `^`, `_`, `\sum`, `\int`, `\cdot`, `\times`, `\pm`, `\pi`, `\theta`, `\begin{bmatrix}`. Keep each line under about 60 TeX characters so it fits portrait.
- Set the size on the element: `font-size: var(--mo-text-subtitle)` for derivations, `var(--mo-text-title)` for a single formula. KaTeX scales its own subscripts from that size; keep the base large enough that they stay legible.
- Stack lines in a flex column with a gap, centred, one step per line.
- For a plot, compute the curve with `d3.line` over 50 to 100 sampled points and draw it with GSAP on `strokeDashoffset`; label axes in HTML.

## Don't

- Do not use `\htmlClass`, `\href`, `\url` or other commands that need trust; they render as errors.
- Do not split one formula into several KaTeX calls to colour single terms; reveal whole lines instead.
- Do not use `transform: scale` to fit a long formula; shorten the line or split the derivation.
- Do not show more than four lines at once.

## runtime@1.2 patterns

Prefer `equation` for a single formula with its parts revealed on words, and `graphPlot` for a function curve with labelled axes. Declare the libraries the catalog lists for each.

```js
const line = ctx.katex("x = \\frac{-b \\pm \\sqrt{b^2 - 4ac}}{2a}", { displayMode: true });
```

## Examples

#### Example (runtime@1.2): Solving a linear equation step by step

Narration: "Start with two x plus three equals eleven. Subtract three from both sides, so two x equals eight. Therefore x equals four."

Libraries: katex

```js
const settle = (time) => Math.min(Math.max(time, 0), Math.max(ctx.duration - 0.9, 0));
const cue = (term, fallbackIndex) => {
  const key = String(term).toLowerCase();
  const hit = ctx.words.find(
    (word) => word.text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "") === key,
  );
  const word = hit ?? ctx.words[Math.min(fallbackIndex, ctx.words.length - 1)];
  return settle(word.start);
};
const steps = [
  { tex: "2x + 3 = 11", at: 0.2 },
  { tex: "2x = 8", at: cue("so", 13) },
  { tex: "x = 4", at: cue("therefore", 18) },
];
const column = document.createElement("div");
column.className = "steps";
ctx.root.append(column);
const lines = steps.map((step, index) => {
  const row = document.createElement("div");
  row.className = index === steps.length - 1 ? "row result" : "row";
  row.append(ctx.katex(step.tex, { displayMode: true }));
  column.append(row);
  ctx.timeline.from(row, { opacity: 0, y: 28, duration: 0.5, ease: "power3.out" }, step.at);
  return row;
});
lines.slice(0, -1).forEach((row, index) => {
  ctx.timeline.to(row, { opacity: 0.72, duration: 0.3 }, steps[index + 1].at);
});
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
}
.mo-s-demo .steps {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: calc(var(--mo-unit) * 2);
}
.mo-s-demo .row {
  font-size: var(--mo-text-title);
  color: var(--mo-text);
  padding: calc(var(--mo-unit) * 0.5) calc(var(--mo-unit) * 2);
  border-radius: calc(var(--mo-unit) * 1);
}
.mo-s-demo .result {
  color: var(--mo-accent);
  background: var(--mo-surface);
}
```

#### Example (runtime@1.2): A parabola and its formula

Narration: "The function y equals x squared makes a parabola. It falls to zero at the origin and rises again on both sides."

Libraries: katex, d3

```js
const settle = (time) => Math.min(Math.max(time, 0), Math.max(ctx.duration - 0.9, 0));
const width = Math.round(ctx.safeArea.width * (ctx.aspect === "16:9" ? 0.5 : 0.9));
const height = Math.round(ctx.safeArea.height * 0.5);
const samples = d3.range(-50, 51).map((step) => step / 25);
const x = d3
  .scaleLinear()
  .domain([-2, 2])
  .range([16, width - 16]);
const y = d3
  .scaleLinear()
  .domain([0, 4])
  .range([height - 16, 16]);
const formula = document.createElement("div");
formula.className = "formula";
formula.append(ctx.katex("y = x^2", { displayMode: true }));
const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
svg.setAttribute("class", "plot");
const axis = document.createElementNS("http://www.w3.org/2000/svg", "line");
axis.setAttribute("x1", "0");
axis.setAttribute("x2", String(width));
axis.setAttribute("y1", String(y(0)));
axis.setAttribute("y2", String(y(0)));
axis.setAttribute("class", "axis");
const curve = document.createElementNS("http://www.w3.org/2000/svg", "path");
curve.setAttribute(
  "d",
  d3
    .line()
    .x((value) => x(value))
    .y((value) => y(value * value))(samples),
);
curve.setAttribute("class", "curve");
svg.append(axis, curve);
ctx.root.append(formula, svg);
const length = curve.getTotalLength();
gsap.set(curve, { strokeDasharray: length, strokeDashoffset: length });
ctx.timeline.from(formula, { opacity: 0, y: 24, duration: 0.5, ease: "power3.out" }, 0.1);
ctx.timeline.from(axis, { opacity: 0, duration: 0.4 }, 0.4);
ctx.timeline.to(
  curve,
  { strokeDashoffset: 0, duration: 1.6, ease: "power1.inOut" },
  settle(ctx.at(Math.min(6, ctx.words.length - 1))),
);
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: row;
  justify-content: space-evenly;
  align-items: center;
  gap: calc(var(--mo-unit) * 4);
}
.mo-s-demo .formula {
  font-size: var(--mo-text-title);
  color: var(--mo-text);
}
.mo-s-demo .plot {
  display: block;
  width: 50%;
  height: auto;
  overflow: visible;
}
.mo-s-demo .axis {
  stroke: var(--mo-border);
  stroke-width: 3;
}
.mo-s-demo .curve {
  fill: none;
  stroke: var(--mo-accent);
  stroke-width: 8;
  stroke-linecap: round;
}
@container stage (aspect-ratio <= 1) {
  .mo-s-demo {
    flex-direction: column;
  }
  .mo-s-demo .plot {
    width: 90%;
  }
}
```
