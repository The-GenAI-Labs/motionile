(() => {
  "use strict";

  const VERSION = 1;
  const RUNTIME = "1.1";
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

  let called = false;
  const sequences = [];
  const unknownAssets = [];

  const normalizeWord = (text) => String(text).toLowerCase().replace(EDGE_PUNCTUATION, "");

  const isObject = (value) => value !== null && typeof value === "object";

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
      throw new Error("GSAP is not loaded; add the runtime gsap script before motionile.js");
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
      throw new TypeError("Media options must be an object");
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

  const missingAsset = (sceneId, assetId, kind) => {
    unknownAssets.push({ sceneId, assetId: String(assetId).slice(0, 64), kind });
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

  const createSceneContext = (entry, aspect, timeline, media) => {
    const { narrationScene, root, index } = entry;
    const spec = ASPECTS[aspect];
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
    return Object.freeze({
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
      stage: Object.freeze({ width: spec.width, height: spec.height }),
      safeArea: Object.freeze({
        x: spec.safe.left,
        y: spec.safe.top,
        width: spec.width - spec.safe.left - spec.safe.right,
        height: spec.height - spec.safe.top - spec.safe.bottom,
      }),
      timeline,
    });
  };

  const collectEntries = (config, narration) => {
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

  const buildTimelines = async (gsap, config, narration, aspect, media) => {
    const entries = collectEntries(config, narration);
    const master = gsap.timeline({ paused: true });
    const scenes = [];
    for (const entry of entries) {
      if (!entry.ready) {
        scenes.push({ id: entry.scene.id, startMs: 0, endMs: 0, contentEndMs: 0 });
        continue;
      }
      const { startMs, durationMs } = entry.narrationScene;
      const child = gsap.timeline();
      await entry.scene.build(createSceneContext(entry, aspect, child, media));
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
      parts.push(paragraph("mo-caption mo-end-card-credits", credits.map(String).join(" \u00b7 ")));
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

  const holdAnimations = () => {
    for (const animation of document.getAnimations()) {
      animation.pause();
      animation.currentTime = 0;
    }
  };

  const run = async (config, aspect) => {
    const gsap = requireGsap();
    const narration = readNarration();
    const media = readMedia();
    await loadFonts();
    const { master, scenes } = await buildTimelines(gsap, config, narration, aspect, media);
    addWatermark(aspect);
    holdAnimations();
    window.__timeline = master;
    window.__composition = Object.freeze({
      version: VERSION,
      runtime: RUNTIME,
      durationMs: Math.round(master.duration() * 1000),
      aspects: Object.freeze([...config.aspects]),
      scenes: Object.freeze(scenes.map((scene) => Object.freeze(scene))),
      media: Object.freeze({
        unknown: Object.freeze(unknownAssets.map((item) => Object.freeze({ ...item }))),
        sequences: sequences.length,
      }),
    });
    await decodeImages();
  };

  const composition = (config) => {
    if (called) {
      throw new Error("Motionile.composition can only be called once");
    }
    called = true;
    validateConfig(config);
    const aspect = readAspect();
    const ready = run(config, aspect);
    window.__ready = ready;
    ready.catch(() => undefined);
    return ready;
  };

  applyBrand();

  Object.defineProperty(window, "__mo_seekMedia", {
    value: seekMedia,
    enumerable: false,
    configurable: false,
    writable: false,
  });

  Object.defineProperty(window, "Motionile", {
    value: Object.freeze({
      version: VERSION,
      runtime: RUNTIME,
      composition,
      frameIndex,
      templates: Object.freeze({ logoReveal, endCard }),
    }),
    enumerable: true,
  });
})();
