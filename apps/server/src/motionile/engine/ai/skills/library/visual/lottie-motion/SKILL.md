---
name: lottie-motion
description: Curated Lottie animations for runtime@1.2 - animated icons and small illustrations (checkmarks, alerts, loaders, sparkles, devices) placed beside the explanation and played in sync with the narration, segment by segment. Prefer the lottieIcon component; call ctx.lottie for custom placement. Only curated slugs from runtimeAssets; never an animation from anywhere else.
metadata:
  layer: visual
---

# Lottie motion

In examples the scene root class is `.mo-s-demo`; replace `demo` with the real scene id. Everything here needs `runtimeVersion: 1.2`, `lottie` in `libraries` and a slug listed in `runtimeAssets`.

## When to use

A small animated icon makes a step, a state or a result feel alive: a check when a test passes, a cross when something fails, a lightbulb for an insight, a gear for work in progress. The icon supports the text; it never replaces the explanation.

## Structure

1. The text of the step appears on its cue.
2. The icon plays once, on the same cue or just after, and settles on its final frame.
3. One icon per idea; at most three icons on screen.

## Do

- Pick the slug from `runtimeAssets` whose tags and description match the meaning (kind `lottie`). Copy it exactly as a string literal. When nothing matches, draw the icon with SVG and GSAP instead.
- Call `const icon = ctx.lottie("SLUG", { segment, speed, loop })` and append the returned `div` yourself, next to the text it belongs to. Add your own class with `classList.add` (keep the `mo-lottie` class the helper sets) and size it with CSS (`width` and `height` in `--mo-unit` multiples); it scales its SVG to the box.
- Time it with GSAP on the host: fade or scale the host in at the cue. The animation itself plays from the scene start; use `segment` to pick the part that should be seen, or reveal the host when the wanted part begins.
- Use `loop: true` only for an idle state that should keep moving (a loader); a one-shot icon holds its last frame.
- Keep icons inside the safe area like any other element; they are measured as media.

## Don't

- Do not reference a slug that is not in `runtimeAssets` (`asset_unknown`), compute a slug or load JSON yourself.
- Do not call `lottie.loadAnimation`, `play`, `goToAndPlay` or `playSegments`; the global is not exposed and those members are banned.
- Do not add the classes `lottie` or `bodymovin` to any element; they trigger auto-loading and are rejected.
- Do not put text over a playing icon.

## runtime@1.2 patterns

`lottieIcon` places one curated animation with a size, an optional caption and a word reference for its entrance; prefer it for a single icon. For a row of steps with an icon each, use `ctx.lottie` per step:

```js
const icon = ctx.lottie("icon-check", { speed: 1 });
icon.classList.add("badge");
```

## Examples

#### Example (runtime@1.2): A check appears when the test passes

Narration: "Run the tests again. This time every case passes, and the build turns green."

Libraries: lottie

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
const row = document.createElement("div");
row.className = "mo-card result";
const label = document.createElement("p");
label.className = "mo-title label";
label.textContent = "All tests pass";
const icon = ctx.lottie("icon-check");
icon.classList.add("badge");
row.append(icon, label);
ctx.root.append(row);
const at = cue("passes", 9);
ctx.timeline.from(row, { opacity: 0, y: 32, duration: 0.5, ease: "power3.out" }, settle(at - 0.4));
ctx.timeline.from(icon, { scale: 0.6, opacity: 0, duration: 0.4, ease: "back.out(2)" }, at);
```

```css
.mo-s-demo {
  display: flex;
  justify-content: center;
  align-items: center;
}
.mo-s-demo .result {
  display: flex;
  flex-direction: row;
  align-items: center;
  gap: calc(var(--mo-unit) * 3);
  padding: calc(var(--mo-unit) * 3) calc(var(--mo-unit) * 5);
}
.mo-s-demo .badge {
  width: calc(var(--mo-unit) * 14);
  height: calc(var(--mo-unit) * 14);
  flex: none;
}
.mo-s-demo .label {
  color: var(--mo-text);
  min-width: 0;
}
@container stage (aspect-ratio <= 1) {
  .mo-s-demo .result {
    flex-direction: column;
  }
}
```

#### Example (runtime@1.2): Three steps, each with its own icon

Narration: "First comes the idea, then the team builds it, and finally every check passes before release."

Libraries: lottie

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
  { label: "Idea", term: "idea", index: 3, icon: ctx.lottie("icon-lightbulb") },
  { label: "Build", term: "builds", index: 7, icon: ctx.lottie("icon-gear") },
  { label: "Release", term: "passes", index: 13, icon: ctx.lottie("icon-check") },
];
const flow = document.createElement("div");
flow.className = "flow";
ctx.root.append(flow);
steps.forEach((step) => {
  const card = document.createElement("div");
  card.className = "mo-card step";
  step.icon.classList.add("badge");
  const text = document.createElement("p");
  text.className = "mo-body text";
  text.textContent = step.label;
  card.append(step.icon, text);
  flow.append(card);
  ctx.timeline.from(
    card,
    { opacity: 0, y: 32, duration: 0.5, ease: "power3.out" },
    cue(step.term, step.index),
  );
});
```

```css
.mo-s-demo {
  display: flex;
  justify-content: center;
  align-items: center;
}
.mo-s-demo .flow {
  display: flex;
  flex-direction: row;
  gap: calc(var(--mo-unit) * 3);
  width: 100%;
}
.mo-s-demo .step {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: calc(var(--mo-unit) * 2);
}
.mo-s-demo .badge {
  width: calc(var(--mo-unit) * 12);
  height: calc(var(--mo-unit) * 12);
}
.mo-s-demo .text {
  color: var(--mo-text);
  text-align: center;
}
@container stage (aspect-ratio <= 1) {
  .mo-s-demo .flow {
    flex-direction: column;
  }
  .mo-s-demo .step {
    flex-direction: row;
  }
}
```
