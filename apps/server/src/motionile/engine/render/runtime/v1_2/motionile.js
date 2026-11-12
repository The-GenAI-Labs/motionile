(() => {
  "use strict";

  const VERSION = 1;
  const RUNTIME = "1.2";
  const ACTIVE_ATTRIBUTE = "data-mo-active";
  const BRAND_SCENE_ATTRIBUTE = "data-mo-brand-scene";
  const BRAND_SCENES = new Set(["brand-intro", "brand-outro"]);
  const SECURE_SCHEME = "https://";
  const ASSET_BASE = `${SECURE_SCHEME}runtime.motionile.local/assets/`;
  const FRAME_EPSILON = 1e-6;
  const MAX_CREDITS = 6;
  const ASPECTS = Object.freeze({
    "16:9": { width: 1920, height: 1080, safe: { left: 96, right: 96, top: 64, bottom: 160 } },
    "9:16": { width: 1080, height: 1920, safe: { left: 72, right: 72, top: 160, bottom: 420 } },
    "1:1": { width: 1080, height: 1080, safe: { left: 72, right: 72, top: 72, bottom: 200 } },
  });
  const ASPECT_LABELS = Object.freeze({ "16:9": "16x9", "9:16": "9x16", "1:1": "1x1" });
  const VARIANT_ORDER = Object.freeze(["16x9", "9x16", "1x1", "original"]);
  const FITS = new Set(["cover", "contain"]);
  const WATERMARK_POSITIONS = new Set(["top-left", "top-right", "bottom-left", "bottom-right"]);
  const INTRO_MOTIONS = new Set(["fade", "scale", "slide"]);
  const HEX_COLOR = /^#[0-9A-Fa-f]{6}$/;
  const FONT_FAMILY = /^[A-Za-z0-9][A-Za-z0-9 ]{0,79}$/;
  const FALLBACK_FONTS = '"Noto Sans", "Noto Sans Devanagari", sans-serif';
  const PLUGIN_NAMES = [
    "TextPlugin",
    "SplitText",
    "DrawSVGPlugin",
    "MorphSVGPlugin",
    "MotionPathPlugin",
    "CustomEase",
  ];
  const EDGE_PUNCTUATION = /^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu;
  const CLOCK_BASE_MS = 1700000001000;
  const UINT32_RANGE = 4294967296;
  const ROUGH_SEED_RANGE = 2147483646;
  const MAX_LOOP_VIOLATIONS = 20;
  const MAX_SEED_LENGTH = 64;
  const MAX_TEX_LENGTH = 4000;
  const MAX_SCENE_LIBRARIES = 10;
  const MAX_SCENE_COMPONENTS = 6;
  const MAX_LOTTIE_SPEED = 10;
  const COMPONENT_ID = /^[a-z][a-z0-9-]{0,31}$/;
  const COMPONENT_NAME = /^[a-z][A-Za-z0-9]{1,39}$/;
  const ADAPTER_NAME = /^[a-z][A-Za-z0-9-]{0,39}$/;
  const LAYERS = new Set(["back", "front"]);
  const SCHEDULERS = ["requestAnimationFrame", "setTimeout", "setInterval", "requestIdleCallback"];
  const CANCELLERS = [
    "cancelAnimationFrame",
    "clearTimeout",
    "clearInterval",
    "cancelIdleCallback",
  ];
  const LIBRARIES = Object.freeze({
    gsap: Object.freeze({ global: "gsap", exposed: true }),
    three: Object.freeze({ global: "THREE", exposed: true }),
    lottie: Object.freeze({ global: "lottie", exposed: false }),
    anime: Object.freeze({ global: "anime", exposed: true }),
    pixi: Object.freeze({ global: "PIXI", exposed: true }),
    d3: Object.freeze({ global: "d3", exposed: true }),
    katex: Object.freeze({ global: "katex", exposed: true }),
    rough: Object.freeze({ global: "rough", exposed: true }),
    noise: Object.freeze({ global: "MotionileNoise", exposed: false }),
    canvas2d: Object.freeze({ global: null, exposed: false }),
  });
  const GL_FILTERS = Object.freeze({
    9728: "NearestFilter",
    9729: "LinearFilter",
    9984: "NearestMipmapNearestFilter",
    9985: "LinearMipmapNearestFilter",
    9986: "NearestMipmapLinearFilter",
    9987: "LinearMipmapLinearFilter",
  });
  const GL_WRAPS = Object.freeze({
    33071: "ClampToEdgeWrapping",
    33648: "MirroredRepeatWrapping",
    10497: "RepeatWrapping",
  });

  let called = false;
  let phase = "load";
  let libraryDepth = 0;
  let clockMs = 0;
  let timerId = 0;
  let building = null;
  let seeking = null;
  let heavy = null;
  let animePrepared = false;
  let pixiPrepared = false;
  const sequences = [];
  const unknownAssets = [];
  const adapters = [];
  const setups = [];
  const mountedComponents = [];
  const loopViolations = [];
  const trapped = { load: 0, library: 0 };
  const trapFailures = [];
  const components = {};
  const compositionSeed = Math.floor(Math.random() * UINT32_RANGE);
  const preloaded = Object.keys(LIBRARIES).filter((name) => {
    const global = LIBRARIES[name].global;
    return global !== null && window[global] !== undefined;
  });

  const isObject = (value) => value !== null && typeof value === "object";

  const activeScene = () => building?.scene.id ?? seeking?.scene ?? null;

  const trapCall = (api) => {
    timerId += 1;
    if (phase === "load") {
      trapped.load += 1;
    } else if (libraryDepth > 0) {
      trapped.library += 1;
    } else if (loopViolations.length < MAX_LOOP_VIOLATIONS) {
      loopViolations.push(
        Object.freeze({ api, phase, scene: activeScene(), adapter: seeking?.name ?? null }),
      );
    }
    return timerId;
  };

  const lockProperty = (owner, name, value) => {
    try {
      Object.defineProperty(owner, name, { value, configurable: false, writable: false });
    } catch {
      trapFailures.push(name);
    }
  };

  const pinDate = () => {
    const NativeDate = window.Date;
    const pinnedNow = () => CLOCK_BASE_MS + clockMs;
    function PinnedDate(...values) {
      if (new.target === undefined) {
        return new NativeDate(pinnedNow()).toString();
      }
      return values.length === 0 ? new NativeDate(pinnedNow()) : new NativeDate(...values);
    }
    PinnedDate.prototype = NativeDate.prototype;
    PinnedDate.now = pinnedNow;
    PinnedDate.parse = NativeDate.parse;
    PinnedDate.UTC = NativeDate.UTC;
    lockProperty(window, "Date", PinnedDate);
  };

  const installTraps = () => {
    SCHEDULERS.forEach((name) => lockProperty(window, name, () => trapCall(name)));
    CANCELLERS.forEach((name) => lockProperty(window, name, () => undefined));
    pinDate();
    lockProperty(window.performance, "now", () => clockMs);
  };

  installTraps();

  const withLibrary = (operation) => {
    libraryDepth += 1;
    try {
      return operation();
    } finally {
      libraryDepth -= 1;
    }
  };

  const deepFreeze = (value) => {
    if (isObject(value)) {
      Object.values(value).forEach(deepFreeze);
      Object.freeze(value);
    }
    return value;
  };

  const hashText = (text) => {
    let hash = 2166136261;
    for (let index = 0; index < text.length; index += 1) {
      hash ^= text.charCodeAt(index);
      hash = Math.imul(hash, 16777619) >>> 0;
    }
    return hash >>> 0;
  };

  const mulberry32 = (seed) => {
    let state = seed >>> 0;
    return () => {
      state = (state + 0x6d2b79f5) >>> 0;
      let mixed = state;
      mixed = Math.imul(mixed ^ (mixed >>> 15), mixed | 1);
      mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), mixed | 61);
      return ((mixed ^ (mixed >>> 14)) >>> 0) / UINT32_RANGE;
    };
  };

  const seedText = (seed) => {
    if (seed === undefined) {
      return "0";
    }
    if (typeof seed === "number" && Number.isFinite(seed)) {
      return String(seed);
    }
    if (typeof seed === "string" && seed.length <= MAX_SEED_LENGTH) {
      return seed;
    }
    throw new TypeError(
      `A seed must be a finite number or a string of at most ${MAX_SEED_LENGTH} characters`,
    );
  };

  const seedKey = (seed) => `${compositionSeed}:${seedText(seed)}`;

  const randomFromKey = (key) => mulberry32(hashText(key));

  const noiseFromKey = (key) => {
    const { createNoise2D, createNoise3D, alea } = window.MotionileNoise;
    return Object.freeze({ noise2D: createNoise2D(alea(key)), noise3D: createNoise3D(alea(key)) });
  };

  const readLimits = () => {
    const source = isObject(window.__limits) ? window.__limits : {};
    const read = (name) => {
      const value = source[name];
      return Number.isInteger(value) && value > 0 ? value : Infinity;
    };
    return Object.freeze({
      drawCalls: read("maxDrawCalls"),
      triangles: read("maxTriangles"),
      textureBytes: read("maxTextureBytes"),
      pixiObjects: read("maxPixiObjects"),
    });
  };

  const limits = readLimits();

  const reportHeavy = (metric, value, limit) => {
    if (heavy === null && seeking !== null && value > limit) {
      heavy = Object.freeze({ scene: seeking.scene, metric, value, limit });
    }
  };

  const normalizeWord = (text) => String(text).toLowerCase().replace(EDGE_PUNCTUATION, "");

  const readBrand = () => {
    const brand = window.__brand;
    return isObject(brand) && brand.version === 1 ? brand : null;
  };

  const readMedia = () => {
    const media = window.__media;
    if (isObject(media) && typeof media.renderId === "string" && isObject(media.assets)) {
      return media;
    }
    return { renderId: "", assets: {}, logo: null };
  };

  const frameIndex = (timeMs, startMs, fps, frameCount, loop) => {
    const local = timeMs - startMs;
    if (!(local > 0)) {
      return 0;
    }
    const raw = Math.floor((local * fps) / 1000 + FRAME_EPSILON);
    return loop ? raw % frameCount : Math.min(raw, frameCount - 1);
  };

  const channels = (hex) =>
    [1, 3, 5].map((offset) => Number.parseInt(hex.slice(offset, offset + 2), 16));

  const mixColors = (first, second, weight) => {
    const left = channels(first);
    const right = channels(second);
    return `#${left
      .map((value, index) => Math.round(value * weight + right[index] * (1 - weight)))
      .map((value) => value.toString(16).padStart(2, "0"))
      .join("")}`;
  };

  const fontStack = (family) => `"${family}", ${FALLBACK_FONTS}`;

  const applyPalette = (style, palette) => {
    const names = ["background", "surface", "text", "mutedText", "accent", "secondary"];
    if (!isObject(palette) || !names.every((name) => HEX_COLOR.test(String(palette[name])))) {
      return;
    }
    style.setProperty("--mo-brand-background", palette.background);
    style.setProperty("--mo-brand-surface", palette.surface);
    style.setProperty("--mo-brand-text", palette.text);
    style.setProperty("--mo-brand-muted-text", palette.mutedText);
    style.setProperty("--mo-brand-accent", palette.accent);
    style.setProperty("--mo-brand-secondary", palette.secondary);
    style.setProperty("--mo-brand-text-secondary", mixColors(palette.text, palette.mutedText, 0.6));
    style.setProperty("--mo-brand-elevated", mixColors(palette.surface, palette.text, 0.94));
    style.setProperty("--mo-brand-border", mixColors(palette.surface, palette.text, 0.84));
  };

  const applyBrand = () => {
    const brand = readBrand();
    const root = document.documentElement;
    if (brand === null || !root) {
      return;
    }
    applyPalette(root.style, brand.palette);
    if (FONT_FAMILY.test(String(brand.headingFamily))) {
      root.style.setProperty("--mo-brand-font-heading", fontStack(brand.headingFamily));
    }
    if (FONT_FAMILY.test(String(brand.bodyFamily))) {
      root.style.setProperty("--mo-brand-font-body", fontStack(brand.bodyFamily));
    }
  };

  const requireGsap = () => {
    const gsap = window.gsap;
    if (!gsap || typeof gsap.timeline !== "function") {
      throw new Error("GSAP is not loaded; add the gsap library scripts after motionile.js");
    }
    PLUGIN_NAMES.forEach((name) => {
      if (window[name]) {
        gsap.registerPlugin(window[name]);
      }
    });
    return gsap;
  };

  const readNarration = () => {
    const narration = window.__narration;
    if (!narration || narration.version !== VERSION || !Array.isArray(narration.scenes)) {
      throw new Error("window.__narration is missing or has an unsupported version");
    }
    return narration;
  };

  const readAspect = () => {
    const aspect = document.documentElement.dataset.aspect;
    if (!Object.hasOwn(ASPECTS, aspect)) {
      throw new Error(`Unknown aspect "${aspect}" on <html data-aspect>`);
    }
    return aspect;
  };

  const validateConfig = (config) => {
    if (!config || typeof config !== "object") {
      throw new TypeError("Motionile.composition expects { scenes, aspects }");
    }
    if (!Array.isArray(config.aspects) || config.aspects.length === 0) {
      throw new TypeError("aspects must be a non-empty array");
    }
    config.aspects.forEach((aspect) => {
      if (!Object.hasOwn(ASPECTS, aspect)) {
        throw new TypeError(`Unsupported aspect "${aspect}"; use "16:9", "9:16" or "1:1"`);
      }
    });
    if (!Array.isArray(config.scenes) || config.scenes.length === 0) {
      throw new TypeError("scenes must be a non-empty array");
    }
    config.scenes.forEach((scene, index) => {
      if (!scene || typeof scene.id !== "string" || scene.id === "") {
        throw new TypeError(`scenes[${index}].id must be a non-empty string`);
      }
      if (typeof scene.build !== "function") {
        throw new TypeError(`scenes[${index}].build must be a function`);
      }
    });
  };

  const readSceneLibraries = (scene, index) => {
    const names = new Set();
    if (scene.libraries === undefined) {
      return names;
    }
    if (!Array.isArray(scene.libraries) || scene.libraries.length > MAX_SCENE_LIBRARIES) {
      throw new TypeError(
        `scenes[${index}].libraries must be an array of at most ${MAX_SCENE_LIBRARIES} names`,
      );
    }
    scene.libraries.forEach((name) => {
      if (typeof name !== "string" || !Object.hasOwn(LIBRARIES, name)) {
        throw new TypeError(
          `library_unknown: scenes[${index}] declares "${String(name).slice(0, 40)}"`,
        );
      }
      if (names.has(name)) {
        throw new TypeError(`scenes[${index}] declares "${name}" twice`);
      }
      names.add(name);
    });
    return names;
  };

  const readComponentUse = (item, label, ids) => {
    if (!isObject(item) || typeof item.id !== "string" || !COMPONENT_ID.test(item.id)) {
      throw new TypeError(`${label}.id must match ${COMPONENT_ID}`);
    }
    if (typeof item.name !== "string" || !COMPONENT_NAME.test(item.name)) {
      throw new TypeError(`${label}.name must match ${COMPONENT_NAME}`);
    }
    if (!Object.hasOwn(components, item.name)) {
      throw new TypeError(`component_unknown: ${label} names "${item.name}", which is not loaded`);
    }
    if (ids.has(item.id)) {
      throw new TypeError(`${label}.id "${item.id}" is used twice`);
    }
    ids.add(item.id);
    const props = item.props === undefined ? {} : item.props;
    if (!isObject(props) || Array.isArray(props)) {
      throw new TypeError(`${label}.props must be an object`);
    }
    return Object.freeze({
      id: item.id,
      name: item.name,
      props: deepFreeze(structuredClone(props)),
    });
  };

  const readSceneComponents = (scene, index) => {
    if (scene.components === undefined) {
      return Object.freeze([]);
    }
    if (!Array.isArray(scene.components) || scene.components.length > MAX_SCENE_COMPONENTS) {
      throw new TypeError(
        `scenes[${index}].components must be an array of at most ${MAX_SCENE_COMPONENTS} entries`,
      );
    }
    const ids = new Set();
    return Object.freeze(
      scene.components.map((item, position) =>
        readComponentUse(item, `scenes[${index}].components[${position}]`, ids),
      ),
    );
  };

  const libraryGlobal = (name) => {
    const global = LIBRARIES[name].global;
    if (global === null) {
      return null;
    }
    const value = window[global];
    if (value === undefined || value === null) {
      throw new Error(`library_missing: "${name}" is declared but its script is not loaded`);
    }
    return value;
  };

  const readScenePlans = (config) => {
    const plans = config.scenes.map((scene, index) => ({
      libraries: readSceneLibraries(scene, index),
      components: readSceneComponents(scene, index),
    }));
    plans.forEach((plan) => plan.libraries.forEach(libraryGlobal));
    return plans;
  };

  const freezeComponents = () => {
    Object.keys(components).forEach((name) => {
      if (!COMPONENT_NAME.test(name) || typeof components[name] !== "function") {
        throw new TypeError(
          `Motionile.components.${name.slice(0, 40)} must be a component function`,
        );
      }
    });
    Object.freeze(components);
  };

  const createWordLookup = (sceneId, words) => {
    const indexOf = (target, occurrence) => {
      if (typeof target === "number") {
        if (!Number.isInteger(target) || target < 0 || target >= words.length) {
          throw new RangeError(`Scene "${sceneId}" has no word at index ${target}`);
        }
        return target;
      }
      if (typeof target !== "string") {
        throw new TypeError("Word target must be an index or a string");
      }
      const needle = normalizeWord(target);
      let seen = 0;
      for (const word of words) {
        if (needle !== "" && normalizeWord(word.text) === needle) {
          if (seen === occurrence) {
            return word.index;
          }
          seen += 1;
        }
      }
      throw new Error(`Scene "${sceneId}" has no word matching "${target}" (match ${occurrence})`);
    };
    return {
      at: (target, occurrence = 0) => words[indexOf(target, occurrence)].start,
      end: (target, occurrence = 0) => words[indexOf(target, occurrence)].end,
    };
  };

  const assetUrl = (media, assetId, variant) =>
    `${ASSET_BASE}${encodeURIComponent(media.renderId)}/${encodeURIComponent(assetId)}/${variant}`;

  const pickVariant = (variants, aspect) => {
    const label = ASPECT_LABELS[aspect];
    if (variants.includes(label)) {
      return label;
    }
    return VARIANT_ORDER.find((name) => variants.includes(name)) ?? variants[0];
  };

  const readFit = (options) => {
    const fit = options.fit ?? "cover";
    if (!FITS.has(fit)) {
      throw new TypeError(`fit must be "cover" or "contain", not "${fit}"`);
    }
    return fit;
  };

  const readOptions = (options) => {
    if (options === undefined) {
      return {};
    }
    if (!isObject(options)) {
      throw new TypeError("Options must be an object");
    }
    return options;
  };

  const lookupAsset = (media, assetId, kind) => {
    if (typeof assetId !== "string" || !Object.hasOwn(media.assets, assetId)) {
      return null;
    }
    const entry = media.assets[assetId];
    return isObject(entry) && entry.kind === kind ? entry : null;
  };

  const recordUnknown = (sceneId, assetId, kind) => {
    unknownAssets.push({ sceneId, assetId: String(assetId).slice(0, 64), kind });
  };

  const missingAsset = (sceneId, assetId, kind) => {
    recordUnknown(sceneId, assetId, kind);
    const placeholder = document.createElement("div");
    placeholder.className = "mo-media mo-media-missing";
    return placeholder;
  };

  const mediaElement = (assetId, entry, fit) => {
    const element = document.createElement("img");
    element.className = entry.role === "background" ? "mo-media mo-media-fill" : "mo-media";
    element.alt = String(entry.altText ?? "");
    element.decoding = "sync";
    element.draggable = false;
    element.dataset.moAsset = assetId;
    element.dataset.moRole = String(entry.role);
    element.dataset.moFit = fit;
    return element;
  };

  const createMediaApi = (media, sceneId, aspect, scene) => ({
    image: (assetId, options) => {
      const settings = readOptions(options);
      const entry = lookupAsset(media, assetId, "image");
      if (entry === null) {
        return missingAsset(sceneId, assetId, "image");
      }
      const element = mediaElement(assetId, entry, readFit(settings));
      element.src = assetUrl(media, assetId, pickVariant(entry.variants, aspect));
      return element;
    },
    sequence: (assetId, options) => {
      const settings = readOptions(options);
      const entry = lookupAsset(media, assetId, "sequence");
      if (entry === null) {
        return missingAsset(sceneId, assetId, "sequence");
      }
      const start = settings.start ?? 0;
      if (typeof start !== "number" || !Number.isFinite(start) || start < 0) {
        throw new TypeError("sequence start must be a non-negative number of seconds");
      }
      const element = mediaElement(assetId, entry, readFit(settings));
      element.src = assetUrl(media, assetId, "frame-0");
      sequences.push({
        element,
        media,
        assetId,
        startMs: scene.startMs + Math.round(start * 1000),
        sceneStartMs: scene.startMs,
        sceneEndMs: scene.startMs + scene.durationMs,
        isLast: scene.isLast,
        fps: entry.fps,
        frameCount: entry.frameCount,
        loop: settings.loop === true,
        current: 0,
      });
      return element;
    },
  });

  const readRuntimeAsset = (assetId, kinds) => {
    const store = window.__runtimeAssets;
    if (typeof assetId !== "string" || !isObject(store) || !Object.hasOwn(store, assetId)) {
      return null;
    }
    const entry = store[assetId];
    return isObject(entry) && kinds.includes(entry.kind) ? entry : null;
  };

  const assetBytes = (entry) => {
    const text = atob(String(entry.base64));
    const bytes = new Uint8Array(text.length);
    for (let index = 0; index < text.length; index += 1) {
      bytes[index] = text.charCodeAt(index);
    }
    return bytes;
  };

  const requireBuilding = (entry, helper) => {
    if (building !== entry) {
      throw new Error(`${helper} can only be called while scene "${entry.scene.id}" builds`);
    }
  };

  const requireDeclared = (entry, name, helper) => {
    if (name !== "gsap" && !entry.libraries.has(name)) {
      throw new Error(
        `library_undeclared: scene "${entry.scene.id}" uses ${helper} without declaring "${name}"`,
      );
    }
    return libraryGlobal(name);
  };

  const requireLibrary = (entry, name, helper) => {
    requireBuilding(entry, helper);
    return requireDeclared(entry, name, helper);
  };

  const registerAdapter = (entry, name, kind, hooks, element) => {
    const { startMs, durationMs } = entry.narrationScene;
    adapters.push({
      scene: entry.scene.id,
      name,
      kind,
      canvas: element instanceof HTMLCanvasElement,
      startMs,
      durationMs,
      seek: hooks.seek,
      ready: hooks.ready,
      lastMs: null,
    });
  };

  const adapt = (name, instance, hooks) => {
    if (building === null) {
      throw new Error("Motionile.adapt can only be called while a scene builds");
    }
    if (typeof name !== "string" || !ADAPTER_NAME.test(name)) {
      throw new TypeError(`An adapter name must match ${ADAPTER_NAME}`);
    }
    if (!isObject(hooks) || typeof hooks.seek !== "function") {
      throw new TypeError("An adapter needs a seek(tSceneMs) function");
    }
    if (hooks.ready !== undefined && typeof hooks.ready !== "function") {
      throw new TypeError("An adapter ready hook must be a function");
    }
    registerAdapter(building, name, "custom", hooks, instance);
    return instance;
  };

  const readLayer = (settings) => {
    const layer = settings.layer ?? "back";
    if (!LAYERS.has(layer)) {
      throw new TypeError(`layer must be "back" or "front", not "${layer}"`);
    }
    return layer;
  };

  const stageCanvas = (entry, stage, kind, settings) => {
    const canvas = document.createElement("canvas");
    canvas.width = stage.width;
    canvas.height = stage.height;
    canvas.className = "mo-canvas";
    canvas.dataset.moAdapter = kind;
    canvas.dataset.moLayer = readLayer(settings);
    entry.root.prepend(canvas);
    return canvas;
  };

  const readFunction = (value, label, optional) => {
    if (optional && value === undefined) {
      return undefined;
    }
    if (typeof value !== "function") {
      throw new TypeError(`${label} must be a function`);
    }
    return value;
  };

  const readVector = (value, fallback, label) => {
    if (value === undefined) {
      return fallback;
    }
    if (
      !Array.isArray(value) ||
      value.length !== 3 ||
      !value.every((item) => typeof item === "number" && Number.isFinite(item))
    ) {
      throw new TypeError(`${label} must be [x, y, z]`);
    }
    return value;
  };

  const readPositive = (value, fallback, label, maximum = Infinity) => {
    if (value === undefined) {
      return fallback;
    }
    if (typeof value !== "number" || !Number.isFinite(value) || value <= 0 || value > maximum) {
      throw new TypeError(`${label} must be a positive number of at most ${maximum}`);
    }
    return value;
  };

  const threeCamera = (THREE, settings, stage) => {
    const near = readPositive(settings.near, 0.1, "near");
    const far = readPositive(settings.far, 1000, "far");
    const camera =
      settings.orthographic === true
        ? new THREE.OrthographicCamera(
            -stage.width / 2,
            stage.width / 2,
            stage.height / 2,
            -stage.height / 2,
            near,
            far,
          )
        : new THREE.PerspectiveCamera(
            readPositive(settings.fov, 45, "fov", 179),
            stage.width / stage.height,
            near,
            far,
          );
    camera.position.set(...readVector(settings.position, [0, 0, 5], "position"));
    camera.lookAt(...readVector(settings.lookAt, [0, 0, 0], "lookAt"));
    return camera;
  };

  const imageBytes = (image) => {
    if (Array.isArray(image)) {
      return image.reduce((total, item) => total + imageBytes(item), 0);
    }
    if (!isObject(image)) {
      return 0;
    }
    if (ArrayBuffer.isView(image.data)) {
      return image.data.byteLength;
    }
    return (Number(image.width) || 0) * (Number(image.height) || 0) * 4;
  };

  const textureBytes = (texture) => {
    const base = imageBytes(texture.image);
    return texture.generateMipmaps ? Math.ceil((base * 4) / 3) : base;
  };

  const materialsOf = (object) => {
    if (Array.isArray(object.material)) {
      return object.material;
    }
    return isObject(object.material) ? [object.material] : [];
  };

  const sceneTextureBytes = (scene) => {
    const textures = new Set();
    const add = (value) => {
      if (isObject(value) && value.isTexture === true) {
        textures.add(value);
      }
    };
    add(scene.background);
    add(scene.environment);
    scene.traverse((object) => {
      materialsOf(object).forEach((material) => {
        Object.values(material).forEach(add);
        if (isObject(material.uniforms)) {
          Object.values(material.uniforms).forEach((uniform) => add(uniform?.value));
        }
      });
    });
    let total = 0;
    textures.forEach((texture) => {
      total += textureBytes(texture);
    });
    return total;
  };

  const targetBytes = (composer) =>
    [composer.renderTarget1, composer.renderTarget2].reduce(
      (total, target) => total + (isObject(target) ? target.width * target.height * 4 : 0),
      0,
    );

  const pickClip = (clips, selector) => {
    if (selector === undefined || selector === false) {
      return null;
    }
    const list = Array.isArray(clips) ? clips : [];
    const clip =
      selector === true
        ? list[0]
        : typeof selector === "number"
          ? list[selector]
          : list.find((item) => item.name === selector);
    if (clip === undefined) {
      throw new Error(`The model has no animation ${JSON.stringify(selector)}`);
    }
    return clip;
  };

  const embeddedImages = (THREE, parser) => {
    const decoded = new Map();
    const decode = (textureIndex) => {
      const json = parser.json;
      const textureDef = json.textures[textureIndex];
      const source = Array.isArray(json.images) ? json.images[textureDef.source] : undefined;
      if (!isObject(source) || typeof source.bufferView !== "number") {
        return Promise.reject(new Error("glTF textures must be embedded in the GLB"));
      }
      return parser
        .getDependency("bufferView", source.bufferView)
        .then((buffer) =>
          createImageBitmap(new Blob([buffer], { type: String(source.mimeType ?? "image/png") }), {
            premultiplyAlpha: "none",
            colorSpaceConversion: "none",
          }),
        )
        .then((bitmap) => {
          const texture = new THREE.Texture(bitmap);
          const samplers = Array.isArray(json.samplers) ? json.samplers : [];
          const sampler = samplers[textureDef.sampler] ?? {};
          texture.flipY = false;
          texture.name = String(textureDef.name ?? source.name ?? "");
          texture.magFilter = THREE[GL_FILTERS[sampler.magFilter] ?? "LinearFilter"];
          texture.minFilter = THREE[GL_FILTERS[sampler.minFilter] ?? "LinearMipmapLinearFilter"];
          texture.wrapS = THREE[GL_WRAPS[sampler.wrapS] ?? "RepeatWrapping"];
          texture.wrapT = THREE[GL_WRAPS[sampler.wrapT] ?? "RepeatWrapping"];
          texture.generateMipmaps =
            texture.minFilter !== THREE.NearestFilter && texture.minFilter !== THREE.LinearFilter;
          texture.needsUpdate = true;
          parser.associations.set(texture, { textures: textureIndex });
          return texture;
        });
    };
    return {
      name: "MOTIONILE_embedded_images",
      loadTexture: (textureIndex) => {
        if (!decoded.has(textureIndex)) {
          decoded.set(textureIndex, decode(textureIndex));
        }
        return decoded.get(textureIndex);
      },
    };
  };

  const bitmapFromAsset = (entry, orientation) =>
    createImageBitmap(new Blob([assetBytes(entry)], { type: String(entry.contentType) }), {
      imageOrientation: orientation,
      premultiplyAlpha: "none",
      colorSpaceConversion: "none",
    });

  const createThree = (context, options, update) => {
    const { entry, stage, media, aspect } = context;
    const THREE = requireLibrary(entry, "three", "ctx.three");
    const settings = readOptions(options);
    const onUpdate = readFunction(update, "ctx.three update", true);
    const canvas = stageCanvas(entry, stage, "three", settings);
    const renderer = withLibrary(
      () =>
        new THREE.WebGLRenderer({
          canvas,
          antialias: false,
          alpha: true,
          preserveDrawingBuffer: true,
          powerPreference: "low-power",
        }),
    );
    renderer.setPixelRatio(1);
    renderer.setSize(stage.width, stage.height, false);
    renderer.setClearColor(0, 0);
    renderer.info.autoReset = false;
    const scene = new THREE.Scene();
    const camera = threeCamera(THREE, settings, stage);
    const mixers = [];
    let composer = null;
    let measuredTextures = -1;
    let textureTotal = 0;

    const gltf = (assetId, gltfOptions) => {
      requireBuilding(entry, "three.gltf");
      const gltfSettings = readOptions(gltfOptions);
      const group = new THREE.Group();
      const asset = readRuntimeAsset(assetId, ["gltf"]);
      if (asset === null) {
        recordUnknown(entry.scene.id, assetId, "gltf");
        return group;
      }
      const loader = new THREE.GLTFLoader();
      loader.register((parser) => embeddedImages(THREE, parser));
      const loading = withLibrary(() => loader.parseAsync(assetBytes(asset).buffer, ""));
      setups.push(
        loading.then((model) => {
          group.add(model.scene);
          const clip = pickClip(model.animations, gltfSettings.animation);
          if (clip !== null) {
            const mixer = new THREE.AnimationMixer(model.scene);
            const action = mixer.clipAction(clip);
            action.setLoop(
              gltfSettings.loop === false ? THREE.LoopOnce : THREE.LoopRepeat,
              Infinity,
            );
            action.clampWhenFinished = true;
            action.play();
            mixers.push(mixer);
          }
        }),
      );
      return group;
    };

    const texture = (assetId, textureOptions) => {
      requireBuilding(entry, "three.texture");
      const textureSettings = readOptions(textureOptions);
      const result = new THREE.Texture();
      result.colorSpace =
        textureSettings.colorSpace === "linear" ? THREE.LinearSRGBColorSpace : THREE.SRGBColorSpace;
      const asset = readRuntimeAsset(assetId, ["texture", "environment"]);
      if (asset === null) {
        recordUnknown(entry.scene.id, assetId, "texture");
        return result;
      }
      if (asset.kind === "environment") {
        result.mapping = THREE.EquirectangularReflectionMapping;
      }
      setups.push(
        bitmapFromAsset(asset, "flipY").then((bitmap) => {
          result.image = bitmap;
          result.flipY = false;
          result.needsUpdate = true;
        }),
      );
      return result;
    };

    const mediaTexture = (assetId) => {
      requireBuilding(entry, "three.mediaTexture");
      const result = new THREE.Texture();
      result.colorSpace = THREE.SRGBColorSpace;
      const found = lookupAsset(media, assetId, "image");
      if (found === null) {
        recordUnknown(entry.scene.id, assetId, "image");
        return result;
      }
      const image = new Image();
      image.crossOrigin = "anonymous";
      image.decoding = "sync";
      image.src = assetUrl(media, assetId, pickVariant(found.variants, aspect));
      setups.push(
        image.decode().then(() => {
          result.image = image;
          result.needsUpdate = true;
        }),
      );
      return result;
    };

    const mixer = (root) => {
      requireBuilding(entry, "three.mixer");
      const created = new THREE.AnimationMixer(root);
      mixers.push(created);
      return created;
    };

    const postprocessing = () => {
      requireBuilding(entry, "three.postprocessing");
      if (composer === null) {
        composer = new THREE.EffectComposer(renderer);
        composer.setPixelRatio(1);
        composer.setSize(stage.width, stage.height);
        composer.addPass(new THREE.RenderPass(scene, camera));
        composer.addPass(new THREE.OutputPass());
      }
      return composer;
    };

    const api = Object.freeze({
      THREE,
      renderer,
      scene,
      camera,
      canvas,
      width: stage.width,
      height: stage.height,
      gltf,
      texture,
      mediaTexture,
      mixer,
      postprocessing,
    });

    const measure = () => {
      const { info } = renderer;
      reportHeavy("drawCalls", info.render.calls, limits.drawCalls);
      reportHeavy("triangles", info.render.triangles, limits.triangles);
      if (info.memory.textures !== measuredTextures) {
        measuredTextures = info.memory.textures;
        textureTotal = sceneTextureBytes(scene) + (composer === null ? 0 : targetBytes(composer));
      }
      reportHeavy("textureBytes", textureTotal, limits.textureBytes);
    };

    registerAdapter(
      entry,
      "three",
      "three",
      {
        seek: (timeMs) => {
          renderer.info.reset();
          mixers.forEach((item) => item.setTime(timeMs / 1000));
          if (onUpdate !== undefined) {
            onUpdate(timeMs, api);
          }
          if (composer === null) {
            renderer.render(scene, camera);
          } else {
            composer.render(0);
          }
          measure();
        },
      },
      canvas,
    );
    return api;
  };

  const preparePixi = (PIXI) => {
    if (pixiPrepared) {
      return;
    }
    pixiPrepared = true;
    withLibrary(() => {
      [PIXI.Ticker.shared, PIXI.Ticker.system].forEach((ticker) => {
        ticker.autoStart = false;
        ticker.stop();
      });
      PIXI.Assets.setPreferences({ preferWorkers: false });
      PIXI.ParticleBuffer.prototype.generateParticleUpdate = PIXI.generateParticleUpdatePolyfill;
    });
  };

  const pixiUsage = (root, objectLimit) => {
    const sources = new Set();
    const pending = [root];
    let objects = 0;
    while (pending.length > 0 && objects <= objectLimit) {
      const node = pending.pop();
      objects += 1;
      const source = node.texture?.source;
      if (isObject(source)) {
        sources.add(source);
      }
      [node.children, node.particleChildren].forEach((list) => {
        if (Array.isArray(list)) {
          for (const child of list) {
            pending.push(child);
          }
        }
      });
    }
    let bytes = 0;
    sources.forEach((source) => {
      bytes += (Number(source.pixelWidth) || 0) * (Number(source.pixelHeight) || 0) * 4;
    });
    return { objects, bytes };
  };

  const createPixi = (context, setup, update, options) => {
    const { entry, stage } = context;
    const PIXI = requireLibrary(entry, "pixi", "ctx.pixi");
    const onSetup = readFunction(setup, "ctx.pixi setup", false);
    const onUpdate = readFunction(update, "ctx.pixi update", true);
    const canvas = stageCanvas(entry, stage, "pixi", readOptions(options));
    preparePixi(PIXI);
    const app = withLibrary(() => new PIXI.Application());
    const initializing = withLibrary(() =>
      app.init({
        canvas,
        width: stage.width,
        height: stage.height,
        autoStart: false,
        sharedTicker: false,
        preference: ["webgl"],
        preferWebGLVersion: 2,
        antialias: false,
        resolution: 1,
        autoDensity: false,
        preserveDrawingBuffer: true,
        backgroundAlpha: 0,
        gcActive: false,
        hello: false,
        eventFeatures: { move: false, globalMove: false, click: false, wheel: false },
      }),
    );
    setups.push(
      initializing.then(() => {
        withLibrary(() => app.ticker.stop());
        onSetup(app);
      }),
    );
    registerAdapter(
      entry,
      "pixi",
      "pixi",
      {
        seek: (timeMs) => {
          if (onUpdate !== undefined) {
            onUpdate(timeMs, app);
          }
          app.render();
          const usage = pixiUsage(app.stage, limits.pixiObjects);
          reportHeavy("pixiObjects", usage.objects, limits.pixiObjects);
          reportHeavy("textureBytes", usage.bytes, limits.textureBytes);
        },
      },
      canvas,
    );
    return Object.freeze({ app, canvas });
  };

  const createCanvas2d = (context, draw, options) => {
    const { entry, stage } = context;
    requireLibrary(entry, "canvas2d", "ctx.canvas");
    const onDraw = readFunction(draw, "ctx.canvas draw", false);
    const canvas = stageCanvas(entry, stage, "canvas2d", readOptions(options));
    const drawing = canvas.getContext("2d", { alpha: true });
    const label = `${compositionSeed}:${entry.scene.id}:canvas2d:${adapters.length}`;
    const noise = entry.libraries.has("noise") ? noiseFromKey(label) : null;
    registerAdapter(
      entry,
      "canvas2d",
      "canvas2d",
      {
        seek: (timeMs) => {
          drawing.reset();
          onDraw(
            drawing,
            timeMs,
            Object.freeze({
              width: stage.width,
              height: stage.height,
              random: randomFromKey(label),
              noise,
            }),
          );
        },
      },
      canvas,
    );
    return canvas;
  };

  const readSegment = (value, totalFrames) => {
    if (value === undefined) {
      return [0, totalFrames];
    }
    if (
      !Array.isArray(value) ||
      value.length !== 2 ||
      !value.every((item) => typeof item === "number" && Number.isFinite(item)) ||
      value[0] < 0 ||
      value[1] <= value[0] ||
      value[1] > totalFrames
    ) {
      throw new TypeError(`segment must be [startFrame, endFrame] within 0 and ${totalFrames}`);
    }
    return value;
  };

  const lottieImages = (data) =>
    (Array.isArray(data.assets) ? data.assets : [])
      .map((item) => (isObject(item) ? item.p : undefined))
      .filter((path) => typeof path === "string" && path.startsWith("data:image/"));

  const warmImages = (sources) =>
    Promise.all(
      [...new Set(sources)].map((source) => {
        const image = new Image();
        image.decoding = "sync";
        image.src = source;
        return image.decode();
      }),
    );

  const createLottie = (context, assetId, options) => {
    const { entry } = context;
    const lottie = requireLibrary(entry, "lottie", "ctx.lottie");
    const settings = readOptions(options);
    const host = document.createElement("div");
    host.className = "mo-lottie";
    host.dataset.moAdapter = "lottie";
    const asset = readRuntimeAsset(assetId, ["lottie"]);
    if (asset === null) {
      recordUnknown(entry.scene.id, assetId, "lottie");
      return host;
    }
    const data = JSON.parse(String(asset.text));
    const images = lottieImages(data);
    const animation = withLibrary(() =>
      lottie.loadAnimation({
        container: host,
        renderer: "svg",
        autoplay: false,
        loop: false,
        animationData: data,
        rendererSettings: { progressiveLoad: false, hideOnTransparent: true },
      }),
    );
    if (animation.isLoaded !== true) {
      throw new Error(
        `Lottie asset "${assetId}" did not load; text must use embedded glyphs and images data URIs`,
      );
    }
    const [start, end] = readSegment(settings.segment, animation.totalFrames);
    const speed = readPositive(settings.speed, 1, "speed", MAX_LOTTIE_SPEED);
    const loop = settings.loop === true;
    const fps = animation.frameRate;
    setups.push(warmImages(images));
    registerAdapter(
      entry,
      "lottie",
      "lottie",
      {
        seek: (timeMs) => {
          const local = (timeMs / 1000) * fps * speed;
          const length = end - start;
          const frame = loop
            ? start + (local % length)
            : Math.min(start + local, Math.max(start, end - 1));
          animation.goToAndStop(frame, true);
        },
      },
      host,
    );
    return host;
  };

  const prepareAnime = (anime) => {
    if (animePrepared) {
      return;
    }
    animePrepared = true;
    withLibrary(() => {
      anime.engine.useDefaultMainLoop = false;
      anime.engine.pauseOnDocumentHidden = false;
      anime.engine.pause();
    });
  };

  const createAnime = (context, factory) => {
    const { entry } = context;
    const anime = requireLibrary(entry, "anime", "ctx.anime");
    const create = readFunction(factory, "ctx.anime factory", false);
    prepareAnime(anime);
    const timeline = create(anime);
    if (
      !isObject(timeline) ||
      typeof timeline.seek !== "function" ||
      typeof timeline.pause !== "function"
    ) {
      throw new TypeError("ctx.anime factory must return an Anime.js timeline or animation");
    }
    withLibrary(() => timeline.pause());
    registerAdapter(entry, "anime", "anime", {
      seek: (timeMs) => {
        timeline.seek(anime.engine.timeUnit === "s" ? timeMs / 1000 : timeMs);
      },
    });
    return timeline;
  };

  const createMath = (context, tex, options) => {
    const { entry } = context;
    const katex = requireLibrary(entry, "katex", "ctx.katex");
    const settings = readOptions(options);
    if (typeof tex !== "string" || tex.length > MAX_TEX_LENGTH) {
      throw new TypeError(`ctx.katex expects TeX of at most ${MAX_TEX_LENGTH} characters`);
    }
    const display = settings.displayMode === true;
    const element = document.createElement(display ? "div" : "span");
    element.className = "mo-math";
    withLibrary(() =>
      katex.render(tex, element, {
        displayMode: display,
        throwOnError: false,
        output: "html",
        trust: false,
        strict: "warn",
        maxSize: 10,
        maxExpand: 1000,
      }),
    );
    return element;
  };

  const createRough = (context, svg, seed) => {
    const { entry } = context;
    const rough = requireLibrary(entry, "rough", "ctx.rough");
    if (!(svg instanceof SVGSVGElement)) {
      throw new TypeError("ctx.rough expects an <svg> element");
    }
    const roughSeed = (hashText(`${seedKey(seed)}:rough`) % ROUGH_SEED_RANGE) + 1;
    return withLibrary(() => rough.svg(svg, { options: { seed: roughSeed } }));
  };

  const exposedLibrary = (entry, name) => {
    if (typeof name !== "string" || !Object.hasOwn(LIBRARIES, name)) {
      throw new TypeError(
        `library_unknown: "${String(name).slice(0, 40)}" is not a registry library`,
      );
    }
    const value = requireDeclared(entry, name, "ctx.library");
    if (!LIBRARIES[name].exposed) {
      throw new Error(`"${name}" is used through its ctx helper, not ctx.library`);
    }
    return value;
  };

  const componentHost = (ctx, name, id) => {
    const element = document.createElement("div");
    element.className = "mo-component";
    element.dataset.moComponent = name;
    if (id !== null) {
      element.dataset.moComponentId = id;
    }
    ctx.root.append(element);
    return element;
  };

  const mountComponent = (ctx, name, props, host) => {
    const factory = components[name];
    if (typeof factory !== "function") {
      throw new Error(`component_unknown: "${name}" is not a registered component`);
    }
    const result = factory(ctx, props, host);
    const timeline =
      isObject(result) &&
      isObject(result.timeline) &&
      typeof result.timeline.duration === "function"
        ? result.timeline
        : null;
    if (timeline !== null) {
      ctx.timeline.add(timeline, 0);
    }
    const element = isObject(result) && result.element instanceof Element ? result.element : host;
    return { element, timeline };
  };

  const useComponent = (entry, ctx, componentId) => {
    requireBuilding(entry, "ctx.use");
    const declared = entry.components.find((item) => item.id === componentId);
    if (declared === undefined) {
      throw new Error(
        `component_unknown: scene "${entry.scene.id}" did not declare a component "${String(componentId).slice(0, 40)}"`,
      );
    }
    if (entry.mounted.has(declared.id)) {
      throw new Error(`Component "${declared.id}" is already mounted`);
    }
    entry.mounted.add(declared.id);
    const host = componentHost(ctx, declared.name, declared.id);
    const mounted = mountComponent(ctx, declared.name, declared.props, host);
    mountedComponents.push(
      Object.freeze({ scene: entry.scene.id, id: declared.id, name: declared.name }),
    );
    return Object.freeze({
      id: declared.id,
      name: declared.name,
      element: mounted.element,
      timeline: mounted.timeline,
    });
  };

  const createSceneContext = (entry, aspect, timeline, media) => {
    const { narrationScene, root, index } = entry;
    const spec = ASPECTS[aspect];
    const stage = Object.freeze({ width: spec.width, height: spec.height });
    const words = narrationScene.words.map((word, wordIndex) => ({
      index: wordIndex,
      text: word.text,
      start: word.sceneStartMs / 1000,
      end: word.sceneEndMs / 1000,
    }));
    const lookup = createWordLookup(narrationScene.id, words);
    const mediaApi = createMediaApi(media, narrationScene.id, aspect, {
      startMs: narrationScene.startMs,
      durationMs: narrationScene.durationMs,
      isLast: entry.isLast,
    });
    const context = { entry, stage, media, aspect };
    const ctx = Object.freeze({
      id: narrationScene.id,
      index,
      root,
      duration: narrationScene.durationMs / 1000,
      text: narrationScene.text,
      words: Object.freeze(words),
      at: lookup.at,
      end: lookup.end,
      image: mediaApi.image,
      sequence: mediaApi.sequence,
      aspect,
      stage,
      safeArea: Object.freeze({
        x: spec.safe.left,
        y: spec.safe.top,
        width: spec.width - spec.safe.left - spec.safe.right,
        height: spec.height - spec.safe.top - spec.safe.bottom,
      }),
      timeline,
      libraries: Object.freeze([...entry.libraries]),
      three: (options, update) => createThree(context, options, update),
      pixi: (setup, update, options) => createPixi(context, setup, update, options),
      canvas: (draw, options) => createCanvas2d(context, draw, options),
      lottie: (assetId, options) => createLottie(context, assetId, options),
      anime: (factory) => createAnime(context, factory),
      katex: (tex, options) => createMath(context, tex, options),
      rough: (svg, seed) => createRough(context, svg, seed),
      random: (seed) => randomFromKey(seedKey(seed)),
      noise: (seed) => {
        requireDeclared(entry, "noise", "ctx.noise");
        return noiseFromKey(seedKey(seed));
      },
      library: (name) => exposedLibrary(entry, name),
      use: (componentId) => useComponent(entry, ctx, componentId),
    });
    return ctx;
  };

  const collectEntries = (config, narration, plans) => {
    const byId = new Map(narration.scenes.map((scene) => [scene.id, scene]));
    const lastIndex = config.scenes.length - 1;
    return config.scenes.map((scene, index) => {
      const narrationScene = byId.get(scene.id) ?? null;
      const root = document.querySelector(`[data-scene="${CSS.escape(scene.id)}"]`);
      return {
        scene,
        index,
        narrationScene,
        root,
        isLast: index === lastIndex,
        ready: narrationScene !== null && root !== null,
        libraries: plans[index].libraries,
        components: plans[index].components,
        mounted: new Set(),
      };
    });
  };

  const stageElement = () => document.querySelector(".mo-stage");

  const activateScenes = (entries, timeMs) => {
    const lastIndex = entries.length - 1;
    let brandScene = false;
    entries.forEach((entry, position) => {
      if (!entry.ready) {
        return;
      }
      const { startMs, durationMs } = entry.narrationScene;
      const active = timeMs >= startMs && (timeMs < startMs + durationMs || position === lastIndex);
      entry.root.toggleAttribute(ACTIVE_ATTRIBUTE, active);
      brandScene = brandScene || (active && BRAND_SCENES.has(entry.scene.id));
    });
    stageElement()?.toggleAttribute(BRAND_SCENE_ATTRIBUTE, brandScene);
  };

  const buildScene = async (entry, ctx) => {
    building = entry;
    try {
      await entry.scene.build(ctx);
    } finally {
      building = null;
    }
  };

  const buildTimelines = async (gsap, config, narration, aspect, media, plans) => {
    const entries = collectEntries(config, narration, plans);
    const master = gsap.timeline({ paused: true });
    const scenes = [];
    for (const entry of entries) {
      if (!entry.ready) {
        scenes.push({ id: entry.scene.id, startMs: 0, endMs: 0, contentEndMs: 0 });
        continue;
      }
      const { startMs, durationMs } = entry.narrationScene;
      const child = gsap.timeline();
      await buildScene(entry, createSceneContext(entry, aspect, child, media));
      const contentSeconds = child.duration();
      if (contentSeconds < durationMs / 1000) {
        child.set({}, {}, durationMs / 1000);
      }
      master.add(child, startMs / 1000);
      scenes.push({
        id: entry.scene.id,
        startMs,
        endMs: startMs + durationMs,
        contentEndMs: Math.round(startMs + contentSeconds * 1000),
      });
    }
    const totalSeconds = narration.totalDurationMs / 1000;
    if (master.duration() < totalSeconds) {
      master.set({}, {}, totalSeconds);
    }
    master.eventCallback("onUpdate", () => activateScenes(entries, master.time() * 1000));
    activateScenes(entries, 0);
    return { master, entries, scenes };
  };

  const loadFonts = async () => {
    const faces = Array.from(document.fonts);
    await Promise.all(faces.map((face) => face.load().catch(() => face)));
    await document.fonts.ready;
    const failed = faces.filter((face) => face.status === "error");
    if (failed.length > 0) {
      throw new Error(`Fonts failed to load: ${failed.map((face) => face.family).join(", ")}`);
    }
  };

  const decodeImages = async () => {
    const images = Array.from(document.images);
    await Promise.all(
      images.map((image) =>
        image.decode().catch(() => {
          throw new Error(
            `Image failed to decode: ${image.id || image.alt || image.src.slice(0, 40)}`,
          );
        }),
      ),
    );
  };

  const isSequenceShown = (sequence, timeMs) =>
    timeMs >= sequence.sceneStartMs && (timeMs < sequence.sceneEndMs || sequence.isLast);

  const seekMedia = async (timeMs) => {
    const pending = [];
    for (const sequence of sequences) {
      if (!isSequenceShown(sequence, timeMs)) {
        continue;
      }
      const index = frameIndex(
        timeMs,
        sequence.startMs,
        sequence.fps,
        sequence.frameCount,
        sequence.loop,
      );
      if (index === sequence.current) {
        continue;
      }
      sequence.current = index;
      sequence.element.src = assetUrl(sequence.media, sequence.assetId, `frame-${index}`);
      pending.push(
        sequence.element.decode().catch(() => {
          throw new Error(`Frame ${index} of asset ${sequence.assetId} failed to decode`);
        }),
      );
    }
    await Promise.all(pending);
    return pending.length;
  };

  const runtimeStatus = () => ({
    loopViolations: loopViolations.map((item) => ({ ...item })),
    heavy: heavy === null ? null : { ...heavy },
  });

  const seekAdapters = async (timeMs) => {
    clockMs = Number.isFinite(timeMs) ? Math.max(0, timeMs) : 0;
    const previous = phase;
    phase = "seek";
    try {
      for (const adapter of adapters) {
        const local = Math.min(Math.max(clockMs - adapter.startMs, 0), adapter.durationMs);
        if (adapter.lastMs === local) {
          continue;
        }
        seeking = adapter;
        adapter.seek(local);
        adapter.lastMs = local;
      }
    } finally {
      seeking = null;
      phase = previous;
    }
    await Promise.all(adapters.map((adapter) => adapter.ready?.()));
    return runtimeStatus();
  };

  const logoElement = (className) => {
    const media = readMedia();
    const logo = media.logo;
    if (!isObject(logo) || typeof logo.assetId !== "string") {
      return null;
    }
    const element = document.createElement("img");
    element.className = className;
    element.alt = "";
    element.decoding = "sync";
    element.draggable = false;
    element.dataset.moLogo = "";
    element.src = assetUrl(media, logo.assetId, logo.variant ?? "original");
    return element;
  };

  const addWatermark = (aspect) => {
    const brand = readBrand();
    const watermark = brand?.watermark;
    if (!isObject(watermark) || watermark.enabled !== true) {
      return;
    }
    const element = logoElement("mo-watermark");
    const logo = readMedia().logo;
    if (element === null || !isObject(logo)) {
      return;
    }
    const spec = ASPECTS[aspect];
    const position = WATERMARK_POSITIONS.has(watermark.position)
      ? watermark.position
      : "bottom-right";
    const scale = Math.min(20, Math.max(5, Number(watermark.scalePercent) || 10));
    const opacity = Math.min(80, Math.max(10, Number(watermark.opacityPercent) || 40));
    const ratio = Number(logo.width) > 0 && Number(logo.height) > 0 ? logo.width / logo.height : 1;
    const height = Math.round((Math.min(spec.width, spec.height) * scale) / 100);
    const width = Math.min(Math.round(height * ratio), Math.round(spec.width * 0.3));
    element.dataset.moPosition = position;
    element.dataset.moWatermark = "";
    element.style.width = `${width}px`;
    element.style.height = `${height}px`;
    element.style.opacity = String(opacity / 100);
    (stageElement() ?? document.body).append(element);
  };

  const enterFrom = (motion) => {
    if (motion === "scale") {
      return { opacity: 0, scale: 0.82 };
    }
    if (motion === "slide") {
      return { opacity: 0, y: 48 };
    }
    return { opacity: 0 };
  };

  const logoReveal = (ctx, options) => {
    const settings = readOptions(options);
    const brand = readBrand();
    const element = logoElement("mo-logo");
    if (element === null) {
      return null;
    }
    const holder = document.createElement("div");
    holder.className = "mo-logo-reveal";
    holder.append(element);
    ctx.root.append(holder);
    const requested = settings.motion ?? brand?.intro?.motion;
    const motion = INTRO_MOTIONS.has(requested) ? requested : "fade";
    const duration = Math.min(0.8, ctx.duration * 0.4);
    ctx.timeline.from(element, { ...enterFrom(motion), duration, ease: "power2.out" }, 0);
    return holder;
  };

  const paragraph = (className, text) => {
    const element = document.createElement("p");
    element.className = className;
    element.textContent = text;
    return element;
  };

  const displayUrl = (url) => {
    const text = String(url);
    const bare = text.startsWith(SECURE_SCHEME) ? text.slice(SECURE_SCHEME.length) : text;
    return bare.endsWith("/") ? bare.slice(0, -1) : bare;
  };

  const endCardParts = (card, brand, settings) => {
    const parts = [];
    const logo = settings.logo === false ? null : logoElement("mo-end-card-logo");
    if (logo !== null) {
      parts.push(logo);
    }
    if (typeof card.ctaText === "string" && card.ctaText !== "") {
      parts.push(paragraph("mo-title mo-end-card-cta", card.ctaText));
    }
    if (typeof card.handle === "string" && card.handle !== "") {
      parts.push(paragraph("mo-end-card-handle", card.handle));
    }
    if (typeof card.url === "string" && card.url !== "") {
      parts.push(paragraph("mo-end-card-url", displayUrl(card.url)));
    }
    const credits = Array.isArray(brand?.credits) ? brand.credits.slice(0, MAX_CREDITS) : [];
    if (card.showCredits !== false && credits.length > 0) {
      parts.push(paragraph("mo-caption mo-end-card-credits", credits.map(String).join(" · ")));
    }
    return parts;
  };

  const endCard = (ctx, options) => {
    const settings = readOptions(options);
    const brand = readBrand();
    const card = isObject(brand?.endCard) ? brand.endCard : {};
    const holder = document.createElement("div");
    holder.className = "mo-end-card";
    const parts = endCardParts(card, brand, settings);
    holder.append(...parts);
    ctx.root.append(holder);
    if (parts.length > 0) {
      const stagger = Math.min(0.12, (ctx.duration * 0.3) / parts.length);
      const duration = Math.min(0.5, ctx.duration * 0.3);
      ctx.timeline.from(parts, { opacity: 0, y: 24, duration, stagger, ease: "power2.out" }, 0);
    }
    return holder;
  };

  const templateEndCard = (ctx, options) => {
    if (typeof components.endCard !== "function") {
      return endCard(ctx, options);
    }
    const props = deepFreeze({ ...readOptions(options) });
    return mountComponent(ctx, "endCard", props, componentHost(ctx, "endCard", null)).element;
  };

  const holdAnimations = () => {
    for (const animation of document.getAnimations()) {
      animation.pause();
      animation.currentTime = 0;
    }
  };

  const describeComposition = (master, config, scenes, plans) => {
    const summary = {
      version: VERSION,
      runtime: RUNTIME,
      durationMs: Math.round(master.duration() * 1000),
      aspects: Object.freeze([...config.aspects]),
      scenes: Object.freeze(scenes.map((scene) => Object.freeze(scene))),
      media: Object.freeze({
        unknown: Object.freeze(unknownAssets.map((item) => Object.freeze({ ...item }))),
        sequences: sequences.length,
      }),
      libraries: Object.freeze([...new Set(plans.flatMap((plan) => [...plan.libraries]))].sort()),
      adapters: Object.freeze(
        adapters.map((adapter) =>
          Object.freeze({
            scene: adapter.scene,
            name: adapter.name,
            kind: adapter.kind,
            canvas: adapter.canvas,
          }),
        ),
      ),
      components: Object.freeze([...mountedComponents]),
    };
    Object.defineProperties(summary, {
      loopViolations: {
        enumerable: true,
        get: () => loopViolations.map((item) => ({ ...item })),
      },
      heavy: { enumerable: true, get: () => (heavy === null ? null : { ...heavy }) },
      trapped: { enumerable: true, get: () => ({ ...trapped }) },
    });
    return Object.freeze(summary);
  };

  const run = async (config, aspect, plans) => {
    const gsap = requireGsap();
    const narration = readNarration();
    const media = readMedia();
    await loadFonts();
    const { master, scenes } = await buildTimelines(gsap, config, narration, aspect, media, plans);
    await Promise.all(setups);
    await document.fonts.ready;
    addWatermark(aspect);
    holdAnimations();
    window.__timeline = master;
    window.__composition = describeComposition(master, config, scenes, plans);
    await decodeImages();
    phase = "idle";
  };

  const requireTraps = () => {
    if (trapFailures.length > 0) {
      throw new Error(`The render traps could not be installed: ${trapFailures.join(", ")}`);
    }
    if (preloaded.length > 0) {
      throw new Error(`Load motionile.js before the library scripts: ${preloaded.join(", ")}`);
    }
  };

  const composition = (config) => {
    if (called) {
      throw new Error("Motionile.composition can only be called once");
    }
    called = true;
    phase = "build";
    requireTraps();
    validateConfig(config);
    freezeComponents();
    const plans = readScenePlans(config);
    const aspect = readAspect();
    const ready = run(config, aspect, plans);
    window.__ready = ready;
    ready.catch(() => undefined);
    return ready;
  };

  applyBrand();

  [
    ["__mo_seekMedia", seekMedia],
    ["__mo_seekAdapters", seekAdapters],
  ].forEach(([name, value]) => {
    Object.defineProperty(window, name, {
      value,
      enumerable: false,
      configurable: false,
      writable: false,
    });
  });

  Object.defineProperty(window, "Motionile", {
    value: Object.freeze({
      version: VERSION,
      runtime: RUNTIME,
      composition,
      frameIndex,
      adapt,
      components,
      templates: Object.freeze({ logoReveal, endCard: templateEndCard }),
    }),
    enumerable: true,
  });
})();
