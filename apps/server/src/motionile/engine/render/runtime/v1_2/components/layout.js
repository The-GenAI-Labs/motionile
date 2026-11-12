(() => {
  "use strict";

  const components = window.Motionile.components;
  const REGION_GAP = 32;
  const SHRINK = 0.92;
  const MAX_SHRINK_STEPS = 24;
  const SPACING_STEPS = [0.75, 0.55, 0.4];
  const ENTRY_SECONDS = 0.5;
  const SECURE_SCHEME = "https://";
  const ASSET_BASE = `${SECURE_SCHEME}runtime.motionile.local/assets/`;
  const MAX_CREDITS = 6;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const LINE_CLEARANCE = 8;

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

  const contentEdges = (box) => {
    const rect = box.getBoundingClientRect();
    const style = getComputedStyle(box);
    const read = (name) => Number.parseFloat(style.getPropertyValue(name)) || 0;
    return {
      top: rect.top + read("border-top-width") + read("padding-top"),
      bottom: rect.bottom - read("border-bottom-width") - read("padding-bottom"),
      left: rect.left + read("border-left-width") + read("padding-left"),
      right: rect.right - read("border-right-width") - read("padding-right"),
    };
  };

  const spills = (box) => {
    if (box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1) {
      return true;
    }
    const edges = contentEdges(box);
    return Array.from(box.children).some((child) => {
      const rect = child.getBoundingClientRect();
      return (
        child.scrollWidth > child.clientWidth + 1 ||
        rect.top < edges.top - 1 ||
        rect.bottom > edges.bottom + 1 ||
        rect.left < edges.left - 1 ||
        rect.right > edges.right + 1
      );
    });
  };

  const overflowing = (boxes) => boxes.some(spills);

  const fit = (box, nodes, containers = []) => {
    const floor = minimumFont();
    const boxes = [box, ...containers];
    let spacing = 0;
    for (let step = 0; step < MAX_SHRINK_STEPS && overflowing(boxes); step += 1) {
      let changed = false;
      nodes.forEach((node) => {
        const size = Number.parseFloat(getComputedStyle(node).fontSize);
        if (size > floor) {
          node.style.fontSize = `${Math.max(floor, Math.floor(size * SHRINK))}px`;
          changed = true;
        }
      });
      if (!changed) {
        if (spacing >= SPACING_STEPS.length) {
          return;
        }
        box.style.setProperty("--mo-c-space", String(SPACING_STEPS[spacing]));
        spacing += 1;
      }
    }
  };

  const latest = (ctx) => Math.max(0, ctx.duration - ENTRY_SECONDS);

  const optionalText = (parent, tag, className, value) => {
    if (typeof value !== "string" || value === "") {
      return null;
    }
    const node = make(tag, className, value);
    parent.append(node);
    return node;
  };

  const motionFrom = (motion) => {
    if (motion === "scale") {
      return { opacity: 0, scale: 0.9 };
    }
    if (motion === "fade") {
      return { opacity: 0 };
    }
    return { opacity: 0, y: 40 };
  };

  const titleCard = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-title-card");
    box.dataset.moAlign = props.align ?? "center";
    box.dataset.moSize =
      props.size ?? (props.region === undefined || props.region === "full" ? "display" : "title");
    const eyebrow = optionalText(box, "p", "mo-c-eyebrow", props.eyebrow);
    const title = make("h1", "mo-title mo-c-title-card-title", props.title);
    box.append(title);
    const rule = make("div", "mo-c-rule");
    box.append(rule);
    const subtitle = optionalText(box, "p", "mo-body mo-c-title-card-subtitle", props.subtitle);
    host.append(box);
    fit(box, [title, ...(subtitle === null ? [] : [subtitle])]);
    const start = timeOf(ctx, props.at, 0);
    const from = motionFrom(props.motion);
    const parts = [eyebrow, title].filter((part) => part !== null);
    timeline.from(
      parts,
      { ...from, duration: ENTRY_SECONDS, stagger: 0.12, ease: "power3.out" },
      start,
    );
    timeline.from(rule, { scaleX: 0, duration: 0.6, ease: "power2.inOut" }, start + 0.2);
    if (subtitle !== null) {
      timeline.from(
        subtitle,
        { ...from, duration: ENTRY_SECONDS, ease: "power3.out" },
        timeOf(ctx, props.subtitleAt, Math.min(start + 0.35, latest(ctx))),
      );
    }
    return { element: box, timeline };
  };

  const lowerThird = (ctx, props, host) => {
    place(host, ctx, "full");
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-lower-third");
    box.dataset.moSide = props.side ?? "left";
    const bar = make("div", "mo-c-lower-third-bar");
    const panel = make("div", "mo-c-lower-third-panel");
    const name = make("p", "mo-c-lower-third-title", props.title);
    panel.append(name);
    const role = optionalText(panel, "p", "mo-c-lower-third-subtitle", props.subtitle);
    box.append(bar, panel);
    host.append(box);
    const start = timeOf(ctx, props.at, 0);
    timeline.from(bar, { scaleY: 0, duration: 0.35, ease: "power2.out" }, start);
    const hidden = props.side === "right" ? "inset(0% 0% 0% 100%)" : "inset(0% 100% 0% 0%)";
    timeline.fromTo(
      panel,
      { clipPath: hidden },
      { clipPath: "inset(0% 0% 0% 0%)", duration: ENTRY_SECONDS, ease: "power3.out" },
      start + 0.15,
    );
    timeline.from(
      [name, ...(role === null ? [] : [role])],
      { opacity: 0, x: -24, duration: 0.4, stagger: 0.1, ease: "power2.out" },
      start + 0.3,
    );
    if (props.until !== undefined) {
      const end = Math.max(start + 1, timeOf(ctx, props.until, ctx.duration));
      timeline.to(box, { opacity: 0, y: 24, duration: 0.4, ease: "power2.in" }, end);
    }
    return { element: box, timeline };
  };

  const splitPanel = (side, content) => {
    const panel = make("section", "mo-c-split-panel");
    panel.dataset.moSide = side;
    panel.dataset.moTone = content.tone ?? "neutral";
    const texts = [];
    const label = optionalText(panel, "p", "mo-c-split-label", content.label);
    const heading = make("h2", "mo-c-split-heading", content.heading);
    panel.append(heading);
    texts.push(heading);
    const body = optionalText(panel, "p", "mo-c-split-body", content.body);
    if (body !== null) {
      texts.push(body);
    }
    const items = Array.isArray(content.items) ? content.items : [];
    if (items.length > 0) {
      const list = make("ul", "mo-c-split-items");
      items.forEach((item) => {
        const entry = make("li", "mo-c-split-item", item);
        list.append(entry);
        texts.push(entry);
      });
      panel.append(list);
    }
    if (label !== null) {
      texts.push(label);
    }
    return { panel, texts };
  };

  const splitScreen = (ctx, props, host) => {
    place(host, ctx, "full");
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-split");
    box.toggleAttribute("data-mo-stacked", stacked(ctx));
    const first = splitPanel("first", props.first);
    const second = splitPanel("second", props.second);
    const divider = make("div", "mo-c-split-divider");
    divider.dataset.moDivider = props.divider ?? "line";
    const versus = props.divider === "versus" ? make("span", "mo-c-split-versus", "vs") : null;
    if (versus !== null) {
      divider.append(versus);
    }
    box.append(first.panel, divider, second.panel);
    host.append(box);
    fit(box, [...first.texts, ...second.texts], [first.panel, second.panel]);
    const start = timeOf(ctx, props.at, 0);
    const offset = stacked(ctx) ? { y: -40 } : { x: -60 };
    const opposite = stacked(ctx) ? { y: 40 } : { x: 60 };
    timeline.from(
      first.panel,
      { opacity: 0, ...offset, duration: ENTRY_SECONDS, ease: "power3.out" },
      start,
    );
    const secondAt = timeOf(ctx, props.secondAt, Math.min(start + 0.6, latest(ctx)));
    timeline.from(
      divider,
      { scale: 0, opacity: 0, duration: 0.4, ease: "back.out(2)" },
      secondAt - 0.15,
    );
    timeline.from(
      second.panel,
      { opacity: 0, ...opposite, duration: ENTRY_SECONDS, ease: "power3.out" },
      secondAt,
    );
    return { element: box, timeline };
  };

  const gridColumns = (ctx, count, requested) => {
    if (stacked(ctx)) {
      const portrait = ctx.stage.height > ctx.stage.width;
      const automatic = portrait ? (count <= 3 ? 1 : 2) : count <= 3 ? count : count === 4 ? 2 : 3;
      return Math.min(requested ?? automatic, portrait ? 2 : 3, count);
    }
    const automatic = count <= 4 ? count : 3;
    return Math.min(requested ?? automatic, count);
  };

  const grid = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-grid");
    const items = props.items;
    const columns = gridColumns(ctx, items.length, props.columns);
    box.style.gridTemplateColumns = `repeat(${columns}, minmax(0, 1fr))`;
    box.style.gridTemplateRows = `repeat(${Math.ceil(items.length / columns)}, auto)`;
    const texts = [];
    const cells = items.map((item) => {
      const cell = make("article", "mo-c-grid-cell");
      const value = optionalText(cell, "p", "mo-c-grid-value", item.value);
      const title = make("h3", "mo-c-grid-title", item.title);
      cell.append(title);
      const body = optionalText(cell, "p", "mo-c-grid-body", item.body);
      [value, title, body].forEach((node) => {
        if (node !== null) {
          texts.push(node);
        }
      });
      box.append(cell);
      return cell;
    });
    host.append(box);
    fit(box, texts, cells);
    const start = timeOf(ctx, props.at, 0);
    cells.forEach((cell, index) => {
      const at = timeOf(
        ctx,
        items[index].at,
        Math.min(start + index * (props.stagger ?? 0.15), latest(ctx)),
      );
      timeline.from(
        cell,
        { opacity: 0, y: 32, scale: 0.96, duration: ENTRY_SECONDS, ease: "power3.out" },
        at,
      );
    });
    return { element: box, timeline };
  };

  const calloutSide = (ctx, target, placement) => {
    if (placement !== undefined && placement !== "auto") {
      return placement;
    }
    if (stacked(ctx)) {
      return target.y > 0.5 ? "above" : "below";
    }
    return target.x > 0.5 ? "left" : "right";
  };

  const clamp = (value, low, high) => Math.min(Math.max(value, low), Math.max(low, high));

  const labelPosition = (side, point, size, area, gap) => {
    if (side === "above") {
      return { x: point.x - size.width / 2, y: point.y - gap - size.height };
    }
    if (side === "below") {
      return { x: point.x - size.width / 2, y: point.y + gap };
    }
    if (side === "left") {
      return { x: point.x - gap - size.width, y: point.y - size.height / 2 };
    }
    return { x: point.x + gap, y: point.y - size.height / 2 };
  };

  const anchorOf = (side, position, size) => {
    if (side === "above") {
      return { x: position.x + size.width / 2, y: position.y + size.height };
    }
    if (side === "below") {
      return { x: position.x + size.width / 2, y: position.y };
    }
    if (side === "left") {
      return { x: position.x + size.width, y: position.y + size.height / 2 };
    }
    return { x: position.x, y: position.y + size.height / 2 };
  };

  const callout = (ctx, props, host) => {
    const area = place(host, ctx, "full");
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-callout");
    box.toggleAttribute("data-mo-stacked", stacked(ctx));
    const target = props.target;
    const point = { x: Math.round(target.x * area.width), y: Math.round(target.y * area.height) };
    const side = calloutSide(ctx, target, props.placement);
    const marker = make("div", "mo-c-callout-marker");
    marker.dataset.moMarker = props.marker ?? "ring";
    Object.assign(marker.style, { left: `${point.x}px`, top: `${point.y}px` });
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", "mo-c-callout-line");
    svg.setAttribute("width", String(area.width));
    svg.setAttribute("height", String(area.height));
    svg.setAttribute("viewBox", `0 0 ${area.width} ${area.height}`);
    const line = document.createElementNS(SVG_NS, "line");
    svg.append(line);
    const label = make("div", "mo-c-callout-label");
    const text = make("p", "mo-c-callout-text", props.text);
    label.append(text);
    box.append(svg, marker, label);
    host.append(box);
    const size = { width: label.offsetWidth, height: label.offsetHeight };
    const gap = Math.min(area.width, area.height) * 0.12;
    const wanted = labelPosition(side, point, size, area, gap);
    const position = {
      x: Math.round(clamp(wanted.x, 0, area.width - size.width)),
      y: Math.round(clamp(wanted.y, 0, area.height - size.height)),
    };
    Object.assign(label.style, { left: `${position.x}px`, top: `${position.y}px` });
    const anchor = anchorOf(side, position, size);
    const distance = Math.hypot(anchor.x - point.x, anchor.y - point.y) || 1;
    const direction = { x: (anchor.x - point.x) / distance, y: (anchor.y - point.y) / distance };
    const inner = marker.offsetWidth / 2 + LINE_CLEARANCE;
    const tail = { x: point.x + direction.x * inner, y: point.y + direction.y * inner };
    const tip = {
      x: anchor.x - direction.x * LINE_CLEARANCE,
      y: anchor.y - direction.y * LINE_CLEARANCE,
    };
    line.setAttribute("x1", String(tail.x));
    line.setAttribute("y1", String(tail.y));
    line.setAttribute("x2", String(tip.x));
    line.setAttribute("y2", String(tip.y));
    const length = Math.max(0, distance - inner - LINE_CLEARANCE);
    line.style.strokeDasharray = `${length} ${length + 1}`;
    const start = timeOf(ctx, props.at, 0);
    timeline.from(marker, { opacity: 0, duration: 0.3, ease: "power1.out" }, start);
    timeline.fromTo(
      line,
      { strokeDashoffset: length },
      { strokeDashoffset: 0, duration: 0.45, ease: "power2.out" },
      start + 0.3,
    );
    timeline.from(label, { opacity: 0, duration: 0.35, ease: "power1.out" }, start + 0.75);
    return { element: box, timeline };
  };

  const readBrand = () => {
    const brand = window.__brand;
    return brand !== null && typeof brand === "object" && brand.version === 1 ? brand : null;
  };

  const logoElement = (className) => {
    const media = window.__media;
    const logo = media !== null && typeof media === "object" ? media.logo : null;
    if (logo === null || typeof logo !== "object" || typeof logo.assetId !== "string") {
      return null;
    }
    const element = document.createElement("img");
    element.className = className;
    element.alt = "";
    element.decoding = "sync";
    element.draggable = false;
    element.dataset.moLogo = "";
    element.src = `${ASSET_BASE}${encodeURIComponent(String(media.renderId))}/${encodeURIComponent(
      logo.assetId,
    )}/${logo.variant ?? "original"}`;
    return element;
  };

  const displayUrl = (url) => {
    const text = String(url);
    const bare = text.startsWith(SECURE_SCHEME) ? text.slice(SECURE_SCHEME.length) : text;
    return bare.endsWith("/") ? bare.slice(0, -1) : bare;
  };

  const pick = (override, fallback) =>
    typeof override === "string" && override !== "" ? override : fallback;

  const endCardParts = (card, brand, props) => {
    const parts = [];
    const logo = props.logo === false ? null : logoElement("mo-end-card-logo");
    if (logo !== null) {
      parts.push(logo);
    }
    const cta = pick(props.cta, card.ctaText);
    if (typeof cta === "string" && cta !== "") {
      parts.push(make("p", "mo-title mo-end-card-cta", cta));
    }
    const handle = pick(props.handle, card.handle);
    if (typeof handle === "string" && handle !== "") {
      parts.push(make("p", "mo-end-card-handle", handle));
    }
    const url = pick(props.url, card.url);
    if (typeof url === "string" && url !== "") {
      parts.push(make("p", "mo-end-card-url", displayUrl(url)));
    }
    const credits = Array.isArray(brand?.credits) ? brand.credits.slice(0, MAX_CREDITS) : [];
    const showCredits = props.showCredits ?? card.showCredits;
    if (showCredits !== false && credits.length > 0) {
      parts.push(make("p", "mo-caption mo-end-card-credits", credits.map(String).join(" · ")));
    }
    return parts;
  };

  const endCard = (ctx, props, host) => {
    const brand = readBrand();
    const card =
      brand !== null && typeof brand.endCard === "object" && brand.endCard !== null
        ? brand.endCard
        : {};
    const holder = make("div", "mo-end-card");
    const parts = endCardParts(card, brand, props);
    holder.append(...parts);
    host.append(holder);
    const timeline = window.gsap.timeline();
    if (parts.length > 0) {
      const stagger = Math.min(0.12, (ctx.duration * 0.3) / parts.length);
      const duration = Math.min(0.5, ctx.duration * 0.3);
      timeline.from(parts, { opacity: 0, y: 24, duration, stagger, ease: "power2.out" }, 0);
    }
    return { element: holder, timeline };
  };

  Object.assign(components, { titleCard, lowerThird, splitScreen, grid, callout, endCard });
})();
