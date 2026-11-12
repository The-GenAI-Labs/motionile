---
name: particles-effects
description: Particle fields and fast 2D effects for runtime@1.2 with PixiJS - flowing data packets, sparks, dust, swarms and signal pulses whose every position is computed from the scene time and a seeded layout. Prefer particles3D for a 3D particle cloud and use ctx.pixi for 2D fields. Particles support the explanation and never carry text.
metadata:
  layer: visual
---

# Particles and effects

In examples the scene root class is `.mo-s-demo`; replace `demo` with the real scene id. Everything here needs `runtimeVersion: 1.2` and `pixi` in `libraries`.

## When to use

Many small things move together and their motion is the meaning: requests streaming to a server, molecules diffusing, a crowd converging on one choice, a signal spreading, energy released. One or two moving shapes are clearer with HTML or SVG and GSAP.

## Structure

1. The labelled scene (HTML) is in place first.
2. The particle field starts on its cue and runs at a steady rate; density and speed may change on later cues.
3. The field keeps moving gently to the end, so the last frames are not frozen, but stays sparse near text.

## Do

- Create the field in `setup(app)`: one `PIXI.Container`, then a few hundred `PIXI.Graphics` circles or rectangles at most. The renderer fails a scene above 20,000 display objects (`scene_too_heavy`).
- Precompute every particle's fixed traits (lane, phase, speed, size) in the builder with `ctx.random("name")`, then compute its position in `update(tSceneMs, app)` from those traits and the time only: `x = (startX + speed * seconds) % width`.
- Wrap with modulo for endless streams; never accumulate positions between frames.
- Gate the start with a time comparison (`if (seconds < start) particle.alpha = 0`) rather than tweens on thousands of objects.
- Keep particle colours neutral or the accent, alpha between 0.3 and 0.9, and leave a clear band around text.

## Don't

- Do not use `PIXI.Ticker`, `app.ticker`, `app.start`, `Application`, `Assets` or `AnimatedSprite`; the helper owns the app and they are banned.
- Do not use `Math.random`; seeded traits come from `ctx.random`.
- Do not put text in PixiJS; labels are HTML above the canvas.
- Do not fill the stage edge to edge: the canvas contrast check reads the pixels under every label.

## runtime@1.2 patterns

`particles3D` draws a seeded 3D particle cloud with depth (declare `three`). For 2D flows use `ctx.pixi`:

```js
const rand = ctx.random("lanes");
const traits = Array.from({ length: 120 }, () => ({
  lane: rand(),
  phase: rand(),
  speed: 0.5 + rand(),
}));
```

## Examples

#### Example (runtime@1.2): Requests streaming into a server

Narration: "Thousands of requests arrive every second. Each one travels to the server, which answers them in order."

Libraries: pixi

```js
const settle = (time) => Math.min(Math.max(time, 0), Math.max(ctx.duration - 0.9, 0));
const card = document.createElement("div");
card.className = "mo-card server";
card.textContent = "Server";
const caption = document.createElement("p");
caption.className = "mo-body caption";
caption.textContent = "Thousands of requests per second";
ctx.root.append(caption, card);
const rand = ctx.random("requests");
const { width, height } = ctx.stage;
const lanes = Array.from({ length: 90 }, () => ({
  y: 0.3 + rand() * 0.4,
  phase: rand(),
  speed: 0.18 + rand() * 0.22,
  size: 4 + rand() * 6,
}));
const start = settle(ctx.at(0) + 0.2);
const dots = [];
ctx.pixi(
  (app) => {
    lanes.forEach((lane) => {
      const dot = new PIXI.Graphics()
        .circle(0, 0, lane.size)
        .fill({ color: 0x7aa2ff, alpha: 0.75 });
      dots.push(dot);
      app.stage.addChild(dot);
    });
  },
  (time) => {
    const seconds = time / 1000;
    const span = width * 0.62;
    dots.forEach((dot, index) => {
      const lane = lanes[index];
      const travel = (lane.phase + Math.max(seconds - start, 0) * lane.speed) % 1;
      dot.x = width * 0.1 + travel * span;
      dot.y = lane.y * height;
      dot.alpha = seconds < start ? 0 : 0.35 + 0.5 * (1 - travel);
    });
  },
);
ctx.timeline.from(caption, { opacity: 0, y: 20, duration: 0.5, ease: "power3.out" }, 0.1);
ctx.timeline.from(
  card,
  { opacity: 0, x: 40, duration: 0.5, ease: "power3.out" },
  settle(ctx.at(Math.min(10, ctx.words.length - 1))),
);
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: flex-end;
}
.mo-s-demo .caption {
  align-self: flex-start;
  color: var(--mo-text-secondary);
}
.mo-s-demo .server {
  font-size: var(--mo-text-subtitle);
  color: var(--mo-text);
  margin-bottom: calc(var(--mo-unit) * 2);
}
```

#### Example (runtime@1.2): A signal spreading outward in rings

Narration: "One node sends a message. Its neighbours pass it on, and the signal spreads across the network in rings."

Libraries: pixi

```js
const settle = (time) => Math.min(Math.max(time, 0), Math.max(ctx.duration - 0.9, 0));
const title = document.createElement("h2");
title.className = "mo-title title";
title.textContent = "Gossip spreads in rings";
ctx.root.append(title);
const rand = ctx.random("nodes");
const { width, height } = ctx.stage;
const centerX = width / 2;
const centerY = height * 0.58;
const reach = Math.min(width, height) * 0.36;
const nodes = Array.from({ length: 160 }, () => {
  const angle = rand() * Math.PI * 2;
  const distance = Math.sqrt(rand()) * reach;
  return {
    x: centerX + Math.cos(angle) * distance,
    y: centerY + Math.sin(angle) * distance * 0.8,
    distance,
  };
});
const start = settle(ctx.at(Math.min(3, ctx.words.length - 1)));
const speed = reach / 2.2;
const shapes = [];
ctx.pixi(
  (app) => {
    nodes.forEach((node) => {
      const shape = new PIXI.Graphics().circle(0, 0, 7).fill({ color: 0xffffff, alpha: 1 });
      shape.x = node.x;
      shape.y = node.y;
      shapes.push(shape);
      app.stage.addChild(shape);
    });
  },
  (time) => {
    const front = Math.max(time / 1000 - start, 0) * speed;
    shapes.forEach((shape, index) => {
      const reached = nodes[index].distance <= front;
      const pulse = reached ? Math.max(0, 1 - (front - nodes[index].distance) / (reach * 0.4)) : 0;
      shape.tint = reached ? 0x7aa2ff : 0x5c6370;
      shape.scale.set(1 + pulse * 0.8);
      shape.alpha = reached ? 0.9 : 0.4;
    });
  },
);
ctx.timeline.from(title, { opacity: 0, y: 24, duration: 0.5, ease: "power3.out" }, 0.1);
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  align-items: center;
}
.mo-s-demo .title {
  text-align: center;
}
```
