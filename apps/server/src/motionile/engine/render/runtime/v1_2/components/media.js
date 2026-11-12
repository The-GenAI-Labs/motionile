(() => {
  "use strict";

  const components = window.Motionile.components;
  const REGION_GAP = 32;
  const SHRINK = 0.92;
  const MAX_SHRINK_STEPS = 24;
  const ENTRY_SECONDS = 0.5;
  const FULL_VIEW = "inset(0% 0% 0% 0%)";
  const ZOOM = 12;
  const ICON_SIZES = Object.freeze({ small: 0.28, medium: 0.42, large: 0.6 });

  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined) {
      node.textContent = String(text);
    }
    return node;
  };

  const timeOf = (ctx, reference, fallback) => {
    if (reference === undefined || reference === null) {
      return fallback;
    }
    if (typeof reference.seconds === "number") {
      return Math.min(Math.max(reference.seconds, 0), ctx.duration);
    }
    if (typeof reference.word === "number") {
      return ctx.at(reference.word);
    }
    return ctx.at(reference.text, (reference.occurrence ?? 1) - 1);
  };

  const stacked = (ctx) => ctx.stage.width <= ctx.stage.height;

  const regionRect = (ctx, region) => {
    const { x, y, width, height } = ctx.safeArea;
    const halfHeight = (height - REGION_GAP) / 2;
    const halfWidth = (width - REGION_GAP) / 2;
    const top = { x, y, width, height: halfHeight };
    const bottom = { x, y: y + halfHeight + REGION_GAP, width, height: halfHeight };
    if (region === "top") {
      return top;
    }
    if (region === "bottom") {
      return bottom;
    }
    if (region === "left") {
      return stacked(ctx) ? top : { x, y, width: halfWidth, height };
    }
    if (region === "right") {
      return stacked(ctx) ? bottom : { x: x + halfWidth + REGION_GAP, y, width: halfWidth, height };
    }
    return { x, y, width, height };
  };

  const place = (host, ctx, region) => {
    const rect = regionRect(ctx, region);
    host.dataset.moRegion = region ?? "full";
    Object.assign(host.style, {
      inset: "auto",
      left: `${rect.x}px`,
      top: `${rect.y}px`,
      width: `${rect.width}px`,
      height: `${rect.height}px`,
    });
    return rect;
  };

  const minimumFont = () =>
    Number.parseFloat(
      getComputedStyle(document.documentElement).getPropertyValue("--mo-text-small"),
    ) || 28;

  const shrinkCaption = (caption, limit) => {
    const floor = minimumFont();
    for (let step = 0; step < MAX_SHRINK_STEPS && caption.offsetHeight > limit; step += 1) {
      const size = Number.parseFloat(getComputedStyle(caption).fontSize);
      if (size <= floor) {
        return;
      }
      caption.style.fontSize = `${Math.max(floor, Math.floor(size * SHRINK))}px`;
    }
  };

  const latest = (ctx) => Math.max(0, ctx.duration - ENTRY_SECONDS);

  const mediaFrame = (host, props, element) => {
    const box = make("figure", "mo-c-media");
    const frame = make("div", "mo-c-media-frame");
    frame.dataset.moFrame = props.frame ?? "rounded";
    const inner = make("div", "mo-c-media-inner");
    inner.append(element);
    frame.append(inner);
    box.append(frame);
    let caption = null;
    if (typeof props.caption === "string" && props.caption !== "") {
      caption = make("figcaption", "mo-c-media-caption", props.caption);
      box.append(caption);
    }
    host.append(box);
    if (caption !== null) {
      shrinkCaption(caption, box.clientHeight * 0.25);
    }
    return { box, frame, caption };
  };

  const viewBox = (zoom, focus) => {
    const fx = Math.min(Math.max(focus.x, 0), 1);
    const fy = Math.min(Math.max(focus.y, 0), 1);
    const value = (amount) => `${amount.toFixed(3)}%`;
    return `inset(${value(zoom * fy)} ${value(zoom * (1 - fx))} ${value(zoom * (1 - fy))} ${value(zoom * fx)})`;
  };

  const motionViews = (motion, focus) => {
    if (motion === "zoomOut") {
      return [viewBox(ZOOM, focus), FULL_VIEW];
    }
    if (motion === "panLeft") {
      return [viewBox(ZOOM, { x: 1, y: focus.y }), viewBox(ZOOM, { x: 0, y: focus.y })];
    }
    if (motion === "panRight") {
      return [viewBox(ZOOM, { x: 0, y: focus.y }), viewBox(ZOOM, { x: 1, y: focus.y })];
    }
    return [FULL_VIEW, viewBox(ZOOM, focus)];
  };

  const imageFrame = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const fit = props.fit ?? "cover";
    const image = ctx.image(props.image, { fit });
    const { box, frame, caption } = mediaFrame(host, props, image);
    const start = timeOf(ctx, props.at, 0);
    timeline.from(frame, { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" }, start);
    if (caption !== null) {
      timeline.from(
        caption,
        { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" },
        Math.min(start + 0.3, latest(ctx)),
      );
    }
    const motion = props.motion ?? "kenBurns";
    if (motion !== "none" && image instanceof HTMLImageElement) {
      const focus =
        props.focus ?? (motion === "kenBurns" ? { x: 0.6, y: 0.4 } : { x: 0.5, y: 0.5 });
      const [from, to] = motionViews(motion, focus);
      timeline.fromTo(
        image,
        { objectViewBox: from },
        { objectViewBox: to, duration: Math.max(0.5, ctx.duration - start), ease: "none" },
        start,
      );
    }
    return { element: box, timeline };
  };

  const sequencePlayer = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const sequence = ctx.sequence(props.sequence, {
      fit: props.fit ?? "cover",
      start: props.start ?? 0,
      loop: props.loop === true,
    });
    const { box, frame, caption } = mediaFrame(host, props, sequence);
    const start = timeOf(ctx, props.at, 0);
    timeline.from(frame, { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" }, start);
    if (caption !== null) {
      timeline.from(
        caption,
        { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" },
        Math.min(start + 0.3, latest(ctx)),
      );
    }
    return { element: box, timeline };
  };

  const lottieIcon = (ctx, props, host) => {
    const area = place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("figure", "mo-c-icon");
    box.dataset.moAlign = props.align ?? "center";
    const holder = make("div", "mo-c-icon-art");
    const animation = ctx.lottie(props.asset, {
      loop: props.loop === true,
      speed: props.speed ?? 1,
    });
    holder.append(animation);
    box.append(holder);
    let label = null;
    if (typeof props.label === "string" && props.label !== "") {
      label = make("figcaption", "mo-c-icon-label", props.label);
      box.append(label);
    }
    host.append(box);
    const labelHeight = label === null ? 0 : label.offsetHeight + minimumFont();
    const room = Math.min(area.width, area.height - labelHeight);
    const side = Math.max(
      minimumFont() * 2,
      Math.floor(room * (ICON_SIZES[props.size ?? "medium"] / 0.6)),
    );
    Object.assign(holder.style, { width: `${side}px`, height: `${side}px` });
    const start = timeOf(ctx, props.at, 0);
    timeline.from(holder, { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" }, start);
    if (label !== null) {
      timeline.from(
        label,
        { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" },
        Math.min(start + 0.25, latest(ctx)),
      );
    }
    return { element: box, timeline };
  };

  Object.assign(components, { imageFrame, sequencePlayer, lottieIcon });
})();
