---
name: data-viz
description: Charts for runtime@1.2 laid out with D3 scales and shapes and animated with GSAP - bar, line, area and donut charts, counters, tables and timelines whose values grow in sync with the narration. Prefer the data components (barChart, lineChart, donutChart, counter, table, timeline) and use raw D3 layout only for a chart no component draws. Only for values the user gave or a cited source states.
metadata:
  layer: visual
---

# Data visualisation

In examples the scene root class is `.mo-s-demo`; replace `demo` with the real scene id. Everything here needs `runtimeVersion: 1.2`; raw D3 needs `d3` in `libraries`.

## When to use

The narration compares numbers, shows a trend, a share of a whole or a ranking. Show only values that come from the user's input or a cited source; never invent a number to make a chart look full.

## Structure

1. Title and axis labels appear first, the frame of the chart second.
2. Values grow on the words that name them: a bar rises when its label is spoken, a line draws as the narration walks through time.
3. One value is highlighted when the narration names the takeaway; the others dim to the secondary colour.
4. The full chart holds for the last 0.6 s with every label readable.

## Do

- Use D3 only to compute: `d3.scaleBand`, `d3.scaleLinear`, `d3.line`, `d3.area`, `d3.arc`, `d3.pie`, `d3.max`, `d3.extent`. D3 never touches the DOM here: create elements with `document.createElement` or `createElementNS` and set attributes yourself.
- Animate with GSAP only: bars with `scaleY` from 0 and `transformOrigin: "bottom"`, lines by tweening `strokeDashoffset` from the path length to 0, values with a tweened number object written to `textContent` in `onUpdate`.
- Lay the chart out in a box sized by CSS; read its pixel size from the aspect (`ctx.safeArea`) rather than from the DOM, so the builder stays synchronous and deterministic.
- Label values in HTML next to the bars, at least `--mo-text-small`; round to what the narration says.
- Keep at most 8 bars, 3 lines or 6 donut slices. Sort bars when order carries no meaning.

## Don't

- Do not use `d3.transition`, `d3.timer`, `d3.interval`, `d3.now` or `d3.shuffle`; they are banned and fail the checks.
- Do not draw axis ticks that nobody reads; two or three reference values are enough.
- Do not animate the same bar with a component and your own tween.

## runtime@1.2 patterns

Prefer the components: `barChart` and `lineChart` take labels, values and word references for each reveal; `donutChart` takes slices; `counter` counts to a value on a word; `table` reveals rows; `timeline` places events on a time axis. Declare the libraries the catalog lists for each (the charts need `d3`).

A counter without a component:

```js
const value = { current: 0 };
ctx.timeline.to(
  value,
  {
    current: 42,
    duration: 1.2,
    ease: "power2.out",
    onUpdate: () => {
      number.textContent = String(Math.round(value.current));
    },
  },
  cue("percent", 6),
);
```

## Examples

#### Example (runtime@1.2): Bars that rise as each region is named

Narration: "Last year Asia sold four hundred units, Europe sold two hundred and fifty, and America sold one hundred and twenty."

Libraries: d3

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
const data = [
  { label: "Asia", value: 400, term: "asia", index: 2 },
  { label: "Europe", value: 250, term: "europe", index: 7 },
  { label: "America", value: 120, term: "america", index: 14 },
];
const title = document.createElement("h2");
title.className = "mo-title title";
title.textContent = "Units sold last year";
const chart = document.createElement("div");
chart.className = "chart";
ctx.root.append(title, chart);
const height = ctx.safeArea.height * 0.55;
const y = d3
  .scaleLinear()
  .domain([0, d3.max(data, (item) => item.value)])
  .range([0, height]);
data.forEach((item) => {
  const column = document.createElement("div");
  column.className = "column";
  const amount = document.createElement("div");
  amount.className = "amount";
  amount.textContent = String(item.value);
  const bar = document.createElement("div");
  bar.className = "bar";
  bar.style.height = `${Math.round(y(item.value))}px`;
  const name = document.createElement("div");
  name.className = "name";
  name.textContent = item.label;
  column.append(amount, bar, name);
  chart.append(column);
  const at = cue(item.term, item.index);
  ctx.timeline.from(
    bar,
    { scaleY: 0, transformOrigin: "50% 100%", duration: 0.6, ease: "power3.out" },
    at,
  );
  ctx.timeline.from([amount, name], { opacity: 0, duration: 0.4 }, at + 0.2);
});
ctx.timeline.from(title, { opacity: 0, y: 24, duration: 0.5, ease: "power3.out" }, 0.1);
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: calc(var(--mo-unit) * 3);
}
.mo-s-demo .chart {
  display: flex;
  flex-direction: row;
  align-items: flex-end;
  justify-content: center;
  gap: calc(var(--mo-unit) * 5);
}
.mo-s-demo .column {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: calc(var(--mo-unit) * 1);
  min-width: 0;
}
.mo-s-demo .bar {
  width: calc(var(--mo-unit) * 14);
  background: var(--mo-accent);
  border-radius: calc(var(--mo-unit) * 0.6) calc(var(--mo-unit) * 0.6) 0 0;
}
.mo-s-demo .amount,
.mo-s-demo .name {
  font-size: var(--mo-text-body);
  color: var(--mo-text);
}
.mo-s-demo .name {
  color: var(--mo-text-secondary);
}
@container stage (aspect-ratio <= 1) {
  .mo-s-demo .bar {
    width: calc(var(--mo-unit) * 16);
  }
}
```

#### Example (runtime@1.2): A line that draws through the years

Narration: "Downloads grew slowly at first, then doubled every year. By the fourth year the line is almost vertical."

Libraries: d3

```js
const settle = (time) => Math.min(Math.max(time, 0), Math.max(ctx.duration - 0.9, 0));
const values = [10, 14, 20, 40, 80];
const width = Math.round(ctx.safeArea.width * 0.9);
const height = Math.round(ctx.safeArea.height * 0.55);
const x = d3
  .scaleLinear()
  .domain([0, values.length - 1])
  .range([24, width - 24]);
const y = d3
  .scaleLinear()
  .domain([0, d3.max(values)])
  .range([height - 24, 24]);
const title = document.createElement("h2");
title.className = "mo-title title";
title.textContent = "Downloads per year";
const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
svg.setAttribute("class", "plot");
const base = document.createElementNS("http://www.w3.org/2000/svg", "line");
base.setAttribute("x1", "0");
base.setAttribute("x2", String(width));
base.setAttribute("y1", String(height - 24));
base.setAttribute("y2", String(height - 24));
base.setAttribute("class", "base");
const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
const line = d3
  .line()
  .x((value, index) => x(index))
  .y((value) => y(value))
  .curve(d3.curveMonotoneX);
path.setAttribute("d", line(values));
path.setAttribute("class", "trend");
svg.append(base, path);
const note = document.createElement("p");
note.className = "mo-body note";
note.textContent = "Doubling every year";
ctx.root.append(title, svg, note);
const length = path.getTotalLength();
gsap.set(path, { strokeDasharray: length, strokeDashoffset: length });
const start = settle(ctx.at(0) + 0.3);
const finish = settle(ctx.duration * 0.75);
ctx.timeline.from(title, { opacity: 0, y: 24, duration: 0.5, ease: "power3.out" }, 0.1);
ctx.timeline.to(
  path,
  { strokeDashoffset: 0, duration: Math.max(finish - start, 0.6), ease: "none" },
  start,
);
ctx.timeline.from(note, { opacity: 0, y: 16, duration: 0.4 }, settle(ctx.duration * 0.5));
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  gap: calc(var(--mo-unit) * 2);
}
.mo-s-demo .plot {
  display: block;
  width: 90%;
  height: auto;
  overflow: visible;
}
.mo-s-demo .base {
  stroke: var(--mo-border);
  stroke-width: 3;
}
.mo-s-demo .trend {
  fill: none;
  stroke: var(--mo-accent);
  stroke-width: 8;
  stroke-linecap: round;
}
.mo-s-demo .note {
  color: var(--mo-text-secondary);
}
```
