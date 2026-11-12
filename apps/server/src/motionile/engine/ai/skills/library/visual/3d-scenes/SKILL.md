---
name: 3d-scenes
description: Three.js scenes for runtime@1.2 - rotating devices and products, globes, stacked layers, objects with depth and slow camera moves, driven frame by frame from the scene time, with labels kept in HTML. Prefer the 3D components (deviceMockup3D, globe3D, text3D, isometricStack) and write raw Three.js only when none fits. Not for flat information such as lists, tables or charts.
metadata:
  layer: visual
---

# 3D scenes

In examples the scene root class is `.mo-s-demo`; replace `demo` with the real scene id. Everything here needs `runtimeVersion: 1.2` and `three` in `libraries`.

## When to use

Depth or rotation is the point: a device the viewer should recognise, a globe with routes, layers of a system stacked in space, an object turned to show a hidden side. If the scene would read as well flat, build it with HTML and SVG instead: 3D weighs 6, the heaviest library.

## Structure

1. A short HTML heading or label set appears first, in the DOM above the canvas.
2. The object enters on its cue (scale or drop with GSAP on its Three.js properties).
3. One slow continuous motion carries the scene: a rotation of at most about 40 degrees per second, or a camera dolly. Speed stays constant so every frame is predictable.
4. The last 0.6 s hold the key view; the motion may continue slowly, it must not jump.

## Do

- Start from `const view = ctx.three(options, update)`; take `THREE` and `scene` from the result. Build meshes once in the builder, then let `update(tSceneMs)` set rotation, position and camera from time only, for example `group.rotation.y = start + (time / 1000) * speed`.
- Tween Three.js values with GSAP on `ctx.timeline` (`ctx.timeline.from(mesh.position, { y: 3, duration: 0.6 }, cue)`); the adapter renders after every seek.
- Light with one `AmbientLight` and one `DirectionalLight`; use `MeshStandardMaterial` with `roughness` around 0.5. Keep materials dark and neutral and let one accent part carry the colour.
- Keep geometry modest: boxes, cylinders, spheres with 32 to 48 segments, a few hundred meshes at most. The renderer fails a scene above 400 draw calls or 1,500,000 triangles (`scene_too_heavy`).
- Frame for every aspect: the vertical field of view is fixed, so a tall stage shows the same height and more air left and right. Move the object with `ctx.aspect` when the layout needs a side column.
- Put every label in HTML: a heading in normal flow and captions in a `.mo-card` beside the object. Leave the canvas empty under text.
- For curated models use `view.gltf("SLUG")` with a slug from `runtimeAssets` and add the returned scene to yours inside the promise; check the slug exists before writing the call.

## Don't

- Do not use `setAnimationLoop`, `Clock`, `Timer`, loaders, `requestAnimationFrame` or any counter that grows per frame.
- Do not call `renderer.setPixelRatio` or create your own `WebGLRenderer`; the helper owns both.
- Do not draw text with Three.js for labels; `text3D` exists for a single decorative word.
- Do not spin fast or bounce: fast rotation blurs at 30 fps and fails the visual review.

## runtime@1.2 patterns

Prefer components first: `deviceMockup3D` for a phone or laptop showing a screenshot, `globe3D` for places and routes, `isometricStack` for layered architectures, `text3D` for one word with depth. Declare `three` with each of them.

A time-driven update reads only its argument:

```js
const turn = (time) => -0.6 + (time / 1000) * 0.35;
```

## Examples

#### Example (runtime@1.2): A phone turning to face the viewer

Narration: "The same app runs on every phone. Turn the device and the layout adapts to the screen."

Libraries: three

```js
const heading = document.createElement("h2");
heading.className = "mo-title heading";
heading.textContent = "Every screen";
ctx.root.append(heading);
const view = ctx.three({ fov: 35, position: [0, 0, 8] }, (time) => spin(time));
const { THREE, scene } = view;
const phone = new THREE.Group();
const body = new THREE.Mesh(
  new THREE.BoxGeometry(1.5, 3, 0.16),
  new THREE.MeshStandardMaterial({ color: 0x23262e, roughness: 0.45 }),
);
const screen = new THREE.Mesh(
  new THREE.PlaneGeometry(1.3, 2.7),
  new THREE.MeshStandardMaterial({ color: 0x4f7cff, roughness: 0.3, emissive: 0x1a2a66 }),
);
screen.position.z = 0.081;
phone.add(body, screen);
phone.position.y = -0.4;
scene.add(phone, new THREE.AmbientLight(0xffffff, 0.55));
const sun = new THREE.DirectionalLight(0xffffff, 1.3);
sun.position.set(3, 4, 5);
scene.add(sun);
function spin(time) {
  const seconds = time / 1000;
  phone.rotation.y = -0.9 + Math.min(seconds, ctx.duration) * 0.3;
  phone.rotation.x = 0.12 * Math.sin(seconds * 0.7);
}
ctx.timeline.from(heading, { opacity: 0, y: 24, duration: 0.5, ease: "power3.out" }, 0.1);
ctx.timeline.from(phone.scale, { x: 0.7, y: 0.7, z: 0.7, duration: 0.7, ease: "power3.out" }, 0.2);
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  align-items: center;
}
.mo-s-demo .heading {
  text-align: center;
}
```

#### Example (runtime@1.2): Three layers stacking into a system

Narration: "A web app has three layers. The database stores data, the server applies the rules, and the interface shows the result."

Libraries: three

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
const wide = ctx.aspect === "16:9";
const list = document.createElement("div");
list.className = "mo-stack legend";
ctx.root.append(list);
const view = ctx.three(
  { fov: 40, position: [5, 4.2, 7], lookAt: [wide ? -1.6 : 0, wide ? 0 : -1.2, 0] },
  (time) => turn(time),
);
const { THREE, scene } = view;
const stack = new THREE.Group();
stack.position.set(wide ? 1.4 : 0, wide ? 0 : -1.6, 0);
scene.add(stack, new THREE.AmbientLight(0xffffff, 0.5));
const sun = new THREE.DirectionalLight(0xffffff, 1.2);
sun.position.set(4, 6, 3);
scene.add(sun);
const layers = [
  { label: "Database", term: "database", index: 5, color: 0x3d4452 },
  { label: "Server", term: "server", index: 10, color: 0x4a5568 },
  { label: "Interface", term: "interface", index: 16, color: 0x4f7cff },
];
layers.forEach((layer, index) => {
  const slab = new THREE.Mesh(
    new THREE.BoxGeometry(3, 0.42, 2.2),
    new THREE.MeshStandardMaterial({ color: layer.color, roughness: 0.55 }),
  );
  slab.position.y = index * 0.7 + 2.5;
  slab.visible = false;
  stack.add(slab);
  const item = document.createElement("div");
  item.className = "mo-card item";
  item.textContent = layer.label;
  list.prepend(item);
  const at = cue(layer.term, layer.index);
  ctx.timeline.set(slab, { visible: true }, at);
  ctx.timeline.to(slab.position, { y: index * 0.7, duration: 0.6, ease: "power3.out" }, at);
  ctx.timeline.from(item, { opacity: 0, x: -24, duration: 0.45, ease: "power3.out" }, at);
});
function turn(time) {
  stack.rotation.y = 0.2 + (time / 1000) * 0.12;
}
```

```css
.mo-s-demo {
  display: flex;
  flex-direction: row;
  align-items: center;
}
.mo-s-demo .legend {
  width: 34%;
  min-width: 0;
}
.mo-s-demo .item {
  font-size: var(--mo-text-subtitle);
  color: var(--mo-text);
}
@container stage (aspect-ratio <= 1) {
  .mo-s-demo {
    flex-direction: column;
    justify-content: flex-start;
  }
  .mo-s-demo .legend {
    width: 100%;
  }
}
```
