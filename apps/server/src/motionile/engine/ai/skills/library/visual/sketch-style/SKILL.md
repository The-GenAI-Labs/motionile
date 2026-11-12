---
name: sketch-style
description: Hand-drawn whiteboard looks for runtime@1.2 with Rough.js - sketchy boxes, arrows, circles and underlines drawn on in sync with the narration, with a fixed seed so every render is identical. Prefer the sketchify component to give existing shapes a sketch treatment; call ctx.rough for custom drawings. Pairs well with the whiteboard style; labels stay HTML.
metadata:
  layer: visual
---

# Sketch style

In examples the scene root class is `.mo-s-demo`; replace `demo` with the real scene id. Everything here needs `runtimeVersion: 1.2` and `rough` in `libraries`.

## When to use

The video wants an informal, explained-on-a-whiteboard feel: a quick diagram drawn while it is described, a circled keyword, an arrow scribbled between two ideas. Use it consistently across a video rather than for a single scene.

## Structure

1. HTML labels and the empty drawing surface are in place.
2. Each shape draws on when its term is spoken: the stroke traces its outline over 0.4 to 0.8 s.
3. Arrows draw after the boxes they connect; a circle or underline marks the takeaway last.
4. Everything stays drawn for the last 0.6 s.

## Do

- Create one inline `svg` with `createElementNS`, give it a `viewBox` that matches the box it fills, and call `const pen = ctx.rough(svg)` once. `ctx.rough` supplies a fixed non-zero seed; pass a second argument such as `"boxes"` only to vary the hand between drawings.
- Draw with `pen.rectangle`, `pen.ellipse`, `pen.circle`, `pen.line`, `pen.linearPath`, `pen.path`; each returns a `g` element to append to the svg. Use `stroke: "currentColor"` and set the colour with CSS on the svg.
- Draw on with GSAP: for every `path` in the returned group, set `strokeDasharray` and `strokeDashoffset` to `getTotalLength()`, then tween the offset to 0.
- Use `roughness` 1 to 1.8 and `bowing` 1; `fill: "none"` keeps boxes readable, a hachure fill at low opacity is fine behind no text.
- Keep labels in HTML positioned over or beside the drawn boxes with the same grid as the svg.

## Don't

- Do not call `rough.svg` or `rough.canvas` yourself; a missing or zero seed fails with `library_seed_required`, and `newSeed` is banned.
- Do not draw text with Rough.js or put hachure under labels: it fails the contrast check.
- Do not draw more than about a dozen shapes in one scene; sketch strokes multiply paths.

## runtime@1.2 patterns

`sketchify` gives the boxes and connectors of a simple diagram a Rough.js look from props; use it when the diagram itself is simple. For custom drawings:

```js
const pen = ctx.rough(svg);
const box = pen.rectangle(20, 20, 300, 160, { stroke: "currentColor", roughness: 1.4 });
svg.append(box);
```

## Examples

#### Example (runtime@1.2): Two ideas linked by a drawn arrow

Narration: "On the left is the cache, on the right the database. When the cache misses, the request goes to the database."

Libraries: rough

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
const wide = ctx.aspect !== "9:16";
const width = 900;
const height = wide ? 360 : 820;
const board = document.createElement("div");
board.className = "board";
const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
svg.setAttribute("class", "ink");
board.append(svg);
ctx.root.append(board);
const pen = ctx.rough(svg);
const style = { stroke: "currentColor", strokeWidth: 4, roughness: 1.4 };
const boxes = wide
  ? [
      { x: 20, y: 90, label: "Cache", term: "cache", index: 6 },
      { x: 580, y: 90, label: "Database", term: "database", index: 11 },
    ]
  : [
      { x: 300, y: 20, label: "Cache", term: "cache", index: 6 },
      { x: 300, y: 620, label: "Database", term: "database", index: 11 },
    ];
const drawOn = (group, at, duration) => {
  group.querySelectorAll("path").forEach((path) => {
    const length = path.getTotalLength();
    gsap.set(path, { strokeDasharray: length, strokeDashoffset: length });
    ctx.timeline.to(path, { strokeDashoffset: 0, duration, ease: "power1.inOut" }, at);
  });
};
boxes.forEach((box) => {
  const group = pen.rectangle(box.x, box.y, 300, 180, style);
  svg.append(group);
  const label = document.createElement("div");
  label.className = "label";
  label.textContent = box.label;
  label.style.left = `${((box.x + 150) / width) * 100}%`;
  label.style.top = `${((box.y + 90) / height) * 100}%`;
  board.append(label);
  const at = cue(box.term, box.index);
  drawOn(group, at, 0.7);
  ctx.timeline.from(label, { opacity: 0, duration: 0.4 }, at + 0.3);
});
const arrow = wide
  ? pen.linearPath(
      [
        [340, 180],
        [560, 180],
        [530, 160],
        [560, 180],
        [530, 200],
      ],
      style,
    )
  : pen.linearPath(
      [
        [450, 220],
        [450, 600],
        [430, 570],
        [450, 600],
        [470, 570],
      ],
      style,
    );
svg.append(arrow);
drawOn(arrow, cue("misses", 15), 0.6);
```

```css
.mo-s-demo {
  display: flex;
  justify-content: center;
  align-items: center;
}
.mo-s-demo .board {
  position: relative;
  width: 100%;
  max-width: 1500px;
}
.mo-s-demo .ink {
  display: block;
  width: 100%;
  height: auto;
  color: var(--mo-text);
  overflow: visible;
}
.mo-s-demo .label {
  position: absolute;
  transform: translate(-50%, -50%);
  font-size: var(--mo-text-subtitle);
  color: var(--mo-text);
  white-space: nowrap;
}
```

#### Example (runtime@1.2): Circling the word that matters

Narration: "Of all three options, latency is the one users feel first. Keep it low and everything else feels fast."

Libraries: rough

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
const list = document.createElement("div");
list.className = "options";
ctx.root.append(list);
const items = ["Throughput", "Latency", "Cost"].map((text, index) => {
  const item = document.createElement("div");
  item.className = "option";
  const label = document.createElement("span");
  label.className = "word";
  label.textContent = text;
  item.append(label);
  list.append(item);
  ctx.timeline.from(
    item,
    { opacity: 0, y: 24, duration: 0.45, ease: "power3.out" },
    0.2 + index * 0.25,
  );
  return item;
});
const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
svg.setAttribute("viewBox", "0 0 400 140");
svg.setAttribute("preserveAspectRatio", "none");
svg.setAttribute("class", "ring");
items[1].append(svg);
const ring = ctx.rough(svg, "ring").ellipse(200, 70, 380, 120, {
  stroke: "currentColor",
  strokeWidth: 5,
  roughness: 1.6,
});
svg.append(ring);
const at = cue("latency", 5);
ring.querySelectorAll("path").forEach((path) => {
  const length = path.getTotalLength();
  gsap.set(path, { strokeDasharray: length, strokeDashoffset: length });
  ctx.timeline.to(path, { strokeDashoffset: 0, duration: 0.7, ease: "power1.inOut" }, at);
});
```

```css
.mo-s-demo {
  display: flex;
  justify-content: center;
  align-items: center;
}
.mo-s-demo .options {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: calc(var(--mo-unit) * 4);
}
.mo-s-demo .option {
  position: relative;
  padding: calc(var(--mo-unit) * 1.5) calc(var(--mo-unit) * 5);
}
.mo-s-demo .word {
  font-size: var(--mo-text-title);
  color: var(--mo-text);
}
.mo-s-demo .ring {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  color: var(--mo-accent);
  overflow: visible;
}
```
