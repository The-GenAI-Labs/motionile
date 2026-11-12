---
name: generative-canvas
description: Generative backgrounds and patterns for runtime@1.2 drawn with Canvas 2D and seeded simplex noise - flow fields, organic waves, dot grids that breathe, terrain lines and noise textures, each frame a pure function of the scene time and a seed. Use behind or beside the explanation for mood or for natural phenomena; text stays HTML on top.
metadata:
  layer: visual
---

# Generative canvas

In examples the scene root class is `.mo-s-demo`; replace `demo` with the real scene id. Everything here needs `runtimeVersion: 1.2`, `canvas2d` in `libraries`, and `noise` when the drawing uses `ctx.noise`.

## When to use

The idea is organic or statistical: wind, water, heat, randomness that is not random, a field of possibilities, a texture that sets the mood of an opening scene. For shapes the viewer must read precisely, use SVG or a component instead.

## Structure

1. The pattern fades or grows in during the first second, quieter where text sits.
2. It drifts slowly and continuously through the scene; a cue may change its intensity or colour.
3. The text on top carries the message and holds for the last 0.6 s.

## Do

- Call `ctx.canvas(draw)` once. `draw(context, tSceneMs, info)` paints the whole frame: the canvas is cleared before every call, so never rely on what was drawn before. `info.width` and `info.height` are the stage size.
- Take noise once in the builder, `const field = ctx.noise("flow")`, and sample `field.noise3D(x * scale, y * scale, seconds * speed)` with time as the third axis, so motion is smooth and repeatable.
- Precompute any random layout in the builder with `ctx.random("name")` and keep it in arrays.
- Keep the work per frame bounded: a few thousand line segments or dots. Draw lines with one `beginPath` per stroke group.
- Use low alpha (0.2 to 0.5) and the neutral palette, with the accent for at most one layer. Leave a calm area or put a `.mo-card` behind text.
- Gate intensity with time: `const strength = Math.min(seconds / 1.2, 1)`.

## Don't

- Do not call `getContext`, create a `canvas` element, or use `OffscreenCanvas`, `toBlob` or `captureStream`; the helper owns the canvas.
- Do not use `Math.random` or keep counters between frames.
- Do not draw text on the canvas.
- Do not make the whole stage busy at full contrast; the canvas contrast check reads the pixels under every label.

## runtime@1.2 patterns

Breathing value from noise and time:

```js
const field = ctx.noise("waves");
const level = (x, seconds) => field.noise2D(x * 0.004, seconds * 0.25);
```

## Examples

#### Example (runtime@1.2): A flow field behind an opening title

Narration: "Wind never moves in straight lines. It curls and folds around every obstacle in its path."

Libraries: canvas2d, noise

```js
const title = document.createElement("h1");
title.className = "mo-title mo-card title";
title.textContent = "How wind moves";
ctx.root.append(title);
const field = ctx.noise("wind");
const rand = ctx.random("seeds");
const seeds = Array.from({ length: 220 }, () => ({ x: rand(), y: rand() }));
ctx.canvas((context, time, info) => {
  const seconds = time / 1000;
  const strength = Math.min(seconds / 1.2, 1);
  context.strokeStyle = `rgba(150, 175, 255, ${0.35 * strength})`;
  context.lineWidth = 2;
  context.beginPath();
  seeds.forEach((seed) => {
    let x = seed.x * info.width;
    let y = seed.y * info.height;
    context.moveTo(x, y);
    for (let step = 0; step < 18; step += 1) {
      const angle = field.noise3D(x * 0.0016, y * 0.0016, seconds * 0.15) * Math.PI * 2;
      x += Math.cos(angle) * 9;
      y += Math.sin(angle) * 9;
      context.lineTo(x, y);
    }
  });
  context.stroke();
});
ctx.timeline.from(title, { opacity: 0, y: 24, duration: 0.6, ease: "power3.out" }, 0.2);
```

```css
.mo-s-demo {
  display: flex;
  justify-content: center;
  align-items: center;
}
.mo-s-demo .title {
  text-align: center;
  color: var(--mo-text);
  max-width: 90%;
}
```

#### Example (runtime@1.2): A grid of dots that breathes with heat

Narration: "Heat spreads unevenly. Some regions warm up quickly, others stay cool, and the pattern keeps shifting."

Libraries: canvas2d, noise

```js
const label = document.createElement("p");
label.className = "mo-card mo-body label";
label.textContent = "Warm regions glow brighter";
ctx.root.append(label);
const field = ctx.noise("heat");
const spacing = 54;
ctx.canvas((context, time, info) => {
  const seconds = time / 1000;
  const fade = Math.min(seconds / 1, 1);
  for (let y = spacing / 2; y < info.height * 0.7; y += spacing) {
    for (let x = spacing / 2; x < info.width; x += spacing) {
      const heat = (field.noise3D(x * 0.003, y * 0.003, seconds * 0.3) + 1) / 2;
      context.fillStyle = `rgba(255, ${Math.round(120 + 100 * (1 - heat))}, 90, ${(0.15 + 0.6 * heat) * fade})`;
      context.beginPath();
      context.arc(x, y, 6 + heat * 12, 0, Math.PI * 2);
      context.fill();
    }
  }
});
ctx.timeline.from(label, { opacity: 0, y: 24, duration: 0.5, ease: "power3.out" }, 0.3);
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  align-items: center;
}
.mo-s-demo .label {
  color: var(--mo-text);
  text-align: center;
}
```
