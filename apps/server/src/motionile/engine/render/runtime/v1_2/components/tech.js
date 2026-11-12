(() => {
  "use strict";

  const components = window.Motionile.components;
  const REGION_GAP = 32;
  const SHRINK = 0.92;
  const MAX_SHRINK_STEPS = 24;
  const SPACING_STEPS = [0.75, 0.55, 0.4];
  const ENTRY_SECONDS = 0.4;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const TOKEN_FAMILIES = new Set([
    "attribute",
    "builtin",
    "comment",
    "constant",
    "function",
    "keyword",
    "name",
    "number",
    "operator",
    "plain",
    "punctuation",
    "string",
    "tag",
    "type",
    "variable",
  ]);
  const EDGE_CLEARANCE = 10;
  const ARROW_SIZE = 16;
  const STROKE_PAD = 12;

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

  const svgNode = (tag, attributes) => {
    const node = document.createElementNS(SVG_NS, tag);
    Object.entries(attributes).forEach(([name, value]) => node.setAttribute(name, String(value)));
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

  const fitNodes = (box, elements, extraTexts = [], extraContainers = []) => {
    fit(
      box,
      [...elements.map((element) => element.firstChild), ...extraTexts],
      [...elements, ...extraContainers],
    );
    elements.forEach((element) => {
      if (spills(element)) {
        element.dataset.moTight = "";
      }
    });
  };

  const windowChrome = (box, title) => {
    const bar = make("div", "mo-c-window-bar");
    for (let index = 0; index < 3; index += 1) {
      bar.append(make("span", "mo-c-window-light"));
    }
    if (typeof title === "string" && title !== "") {
      bar.append(make("p", "mo-c-window-title", title));
    }
    box.append(bar);
    return bar;
  };

  const tokenLines = (props) => {
    if (Array.isArray(props.highlighted) && props.highlighted.length > 0) {
      return props.highlighted.map((line) =>
        (Array.isArray(line) ? line : []).map((token) => ({
          text: String(token?.t ?? ""),
          family: TOKEN_FAMILIES.has(token?.c) ? token.c : "plain",
        })),
      );
    }
    return String(props.code)
      .replace(/\r\n?/gu, "\n")
      .split("\n")
      .map((text) => [{ text, family: "plain" }]);
  };

  const keepWindow = (rows, focus, body) => {
    if (!spills(body) || rows.length === 0) {
      return;
    }
    const lineHeight = rows[0].row.getBoundingClientRect().height || 1;
    const edges = contentEdges(body);
    const capacity = Math.max(1, Math.floor((edges.bottom - edges.top) / lineHeight));
    const first = focus.length > 0 ? Math.min(...focus) - 1 : 0;
    const start = Math.max(0, Math.min(first - Math.floor(capacity / 3), rows.length - capacity));
    rows.forEach((entry, index) => {
      if (index < start || index >= start + capacity) {
        entry.row.remove();
        entry.kept = false;
      }
    });
  };

  const focusRanges = (lines) => {
    const sorted = [...new Set(lines)].sort((a, b) => a - b);
    const ranges = [];
    sorted.forEach((line) => {
      const last = ranges[ranges.length - 1];
      if (last !== undefined && line === last[1] + 1) {
        last[1] = line;
      } else {
        ranges.push([line, line]);
      }
    });
    return ranges;
  };

  const codeBlock = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-code-window");
    windowChrome(box, props.title);
    const body = make("div", "mo-c-code-body");
    body.toggleAttribute("data-mo-numbers", props.lineNumbers !== false);
    body.dataset.moLanguage = props.language;
    box.append(body);
    const rows = tokenLines(props).map((tokens, index) => {
      const row = make("div", "mo-c-code-line");
      row.dataset.moLine = String(index + 1);
      if (props.lineNumbers !== false) {
        row.append(make("span", "mo-c-code-number", index + 1));
      }
      const code = make("span", "mo-c-code-text");
      tokens.forEach((token) => {
        if (token.text !== "") {
          code.append(make("span", `mo-tok-${token.family}`, token.text));
        }
      });
      row.append(code);
      body.append(row);
      return { row, kept: true };
    });
    host.append(box);
    fit(box, [body], [body]);
    const focus = Array.isArray(props.focusLines) ? props.focusLines : [];
    keepWindow(rows, focus, body);
    const kept = rows.filter((entry) => entry.kept).map((entry) => entry.row);
    const start = timeOf(ctx, props.at, 0);
    timeline.from(box, { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" }, start);
    let revealed = start + ENTRY_SECONDS;
    if (props.reveal !== "none" && kept.length > 0) {
      const step = Math.min(0.08, 1.6 / kept.length);
      timeline.from(kept, { opacity: 0, duration: 0.25, stagger: step, ease: "none" }, start + 0.2);
      revealed = start + 0.2 + step * kept.length + 0.25;
    }
    const focusAt = timeOf(ctx, props.focusAt, Math.min(revealed + 0.3, latest(ctx)));
    focusRanges(focus).forEach(([first, last]) => {
      const top = kept.find((row) => Number(row.dataset.moLine) === first);
      const bottom = [...kept].reverse().find((row) => Number(row.dataset.moLine) === last);
      if (top === undefined || bottom === undefined) {
        return;
      }
      const origin = body.getBoundingClientRect();
      const band = make("div", "mo-c-code-focus");
      const upper = top.getBoundingClientRect().top - origin.top;
      const lower = bottom.getBoundingClientRect().bottom - origin.top;
      Object.assign(band.style, {
        top: `${Math.round(upper)}px`,
        height: `${Math.round(lower - upper)}px`,
      });
      body.prepend(band);
      timeline.from(band, { opacity: 0, duration: 0.35, ease: "power1.out" }, focusAt);
    });
    return { element: box, timeline };
  };

  const terminal = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-code-window mo-c-terminal");
    windowChrome(box, props.title);
    const body = make("div", "mo-c-terminal-body");
    box.append(body);
    const prompt = props.prompt ?? "$";
    const rows = props.lines.map((line) => {
      const row = make("div", "mo-c-terminal-line");
      row.dataset.moKind = line.kind;
      const characters = Array.from(String(line.text));
      let typed = null;
      if (line.kind === "command") {
        row.append(make("span", "mo-c-terminal-prompt", prompt));
        typed = make("span", "mo-c-terminal-text");
        row.append(typed);
      } else {
        row.append(make("span", "mo-c-terminal-text", line.text === "" ? " " : line.text));
      }
      body.append(row);
      return { row, line, typed, characters, kept: true };
    });
    rows.forEach((entry) => {
      if (entry.typed !== null) {
        entry.typed.textContent = entry.line.text;
      }
    });
    host.append(box);
    fit(box, [body], [body]);
    while (spills(body) && rows.some((entry) => entry.kept)) {
      const first = rows.find((entry) => entry.kept);
      first.row.remove();
      first.kept = false;
    }
    rows.forEach((entry) => {
      if (entry.typed !== null) {
        entry.typed.textContent = "";
      }
    });
    const speed = props.charactersPerSecond ?? 30;
    const pause = props.pause ?? 0.3;
    let clock = timeOf(ctx, props.at, 0) + ENTRY_SECONDS;
    timeline.from(
      box,
      { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" },
      clock - ENTRY_SECONDS,
    );
    rows.forEach((entry) => {
      const begin = Math.min(Math.max(clock, timeOf(ctx, entry.line.at, clock)), latest(ctx));
      if (!entry.kept) {
        clock = begin;
        return;
      }
      timeline.fromTo(
        entry.row,
        { opacity: 0 },
        { opacity: 1, duration: 0.05, ease: "none" },
        begin,
      );
      if (entry.typed !== null) {
        const duration = Math.max(0.05, entry.characters.length / speed);
        const state = { count: 0 };
        const target = entry.typed;
        const characters = entry.characters;
        timeline.to(
          state,
          {
            count: characters.length,
            duration,
            ease: "none",
            onUpdate: () => {
              target.textContent = characters.slice(0, Math.floor(state.count + 1e-6)).join("");
            },
          },
          begin,
        );
        clock = begin + duration + pause;
      } else {
        clock = begin + pause;
      }
    });
    return { element: box, timeline };
  };

  const cubicPoint = (points, t) => {
    const [p0, p1, p2, p3] = points;
    const u = 1 - t;
    return {
      x: u * u * u * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t * t * t * p3.x,
      y: u * u * u * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t * t * t * p3.y,
    };
  };

  const arrowWings = (tip, from) => {
    const angle = Math.atan2(tip.y - from.y, tip.x - from.x);
    const spread = Math.PI / 7;
    return [angle - spread, angle + spread].map((value) => ({
      x: tip.x - ARROW_SIZE * Math.cos(value),
      y: tip.y - ARROW_SIZE * Math.sin(value),
    }));
  };

  const edgeLayer = (parent, points, options = {}) => {
    const wings = options.arrow === false ? [] : arrowWings(points[3], points[2]);
    const all = [...points, ...wings];
    const left = Math.floor(Math.min(...all.map((point) => point.x)) - STROKE_PAD);
    const top = Math.floor(Math.min(...all.map((point) => point.y)) - STROKE_PAD);
    const right = Math.ceil(Math.max(...all.map((point) => point.x)) + STROKE_PAD);
    const bottom = Math.ceil(Math.max(...all.map((point) => point.y)) + STROKE_PAD);
    const width = right - left;
    const height = bottom - top;
    const svg = svgNode("svg", {
      class: "mo-c-edge",
      width,
      height,
      viewBox: `${left} ${top} ${width} ${height}`,
    });
    Object.assign(svg.style, { left: `${left}px`, top: `${top}px` });
    const [p0, p1, p2, p3] = points;
    const head = wings.map((wing) => `M ${p3.x} ${p3.y} L ${wing.x} ${wing.y}`).join(" ");
    const path = svgNode("path", {
      class: "mo-c-edge-path",
      d: `M ${p0.x} ${p0.y} C ${p1.x} ${p1.y} ${p2.x} ${p2.y} ${p3.x} ${p3.y} ${head}`,
    });
    if (options.dashed === true) {
      path.dataset.moDashed = "";
    }
    svg.append(path);
    parent.append(svg);
    return { svg, path };
  };

  const drawEdge = (timeline, edge, at, duration) => {
    const length = edge.path.getTotalLength();
    edge.path.style.strokeDasharray = `${length} ${length + 1}`;
    timeline.fromTo(
      edge.path,
      { strokeDashoffset: length },
      { strokeDashoffset: 0, duration, ease: "power1.inOut" },
      at,
    );
  };

  const revealEdge = (timeline, edge, at, duration, direction) => {
    const hidden = {
      right: "inset(0% 100% 0% 0%)",
      left: "inset(0% 0% 0% 100%)",
      down: "inset(0% 0% 100% 0%)",
    }[direction];
    timeline.fromTo(
      edge.svg,
      { clipPath: hidden },
      { clipPath: "inset(0% 0% 0% 0%)", duration, ease: "power1.inOut" },
      at,
    );
  };

  const relative = (node, origin) => {
    const rect = node.getBoundingClientRect();
    return {
      left: rect.left - origin.left,
      top: rect.top - origin.top,
      right: rect.right - origin.left,
      bottom: rect.bottom - origin.top,
      cx: rect.left - origin.left + rect.width / 2,
      cy: rect.top - origin.top + rect.height / 2,
    };
  };

  const forwardCurve = (from, to, horizontal) => {
    if (horizontal) {
      const start = { x: from.right + EDGE_CLEARANCE, y: from.cy };
      const end = { x: to.left - EDGE_CLEARANCE, y: to.cy };
      const bend = (end.x - start.x) / 2;
      return [start, { x: start.x + bend, y: start.y }, { x: end.x - bend, y: end.y }, end];
    }
    const start = { x: from.cx, y: from.bottom + EDGE_CLEARANCE };
    const end = { x: to.cx, y: to.top - EDGE_CLEARANCE };
    const bend = (end.y - start.y) / 2;
    return [start, { x: start.x, y: start.y + bend }, { x: end.x, y: end.y - bend }, end];
  };

  const returnCurve = (from, to, horizontal, depth) => {
    if (horizontal) {
      const start = { x: from.cx, y: from.bottom + EDGE_CLEARANCE };
      const end = { x: to.cx, y: to.bottom + EDGE_CLEARANCE };
      return [start, { x: start.x, y: start.y + depth }, { x: end.x, y: end.y + depth }, end];
    }
    const start = { x: from.right + EDGE_CLEARANCE, y: from.cy };
    const end = { x: to.right + EDGE_CLEARANCE, y: to.cy };
    return [start, { x: start.x + depth, y: start.y }, { x: end.x + depth, y: end.y }, end];
  };

  const skipCurve = (from, to, horizontal, depth) => {
    if (horizontal) {
      const start = { x: from.cx, y: from.top - EDGE_CLEARANCE };
      const end = { x: to.cx, y: to.top - EDGE_CLEARANCE };
      return [start, { x: start.x, y: start.y - depth }, { x: end.x, y: end.y - depth }, end];
    }
    const start = { x: from.left - EDGE_CLEARANCE, y: from.cy };
    const end = { x: to.left - EDGE_CLEARANCE, y: to.cy };
    return [start, { x: start.x - depth, y: start.y }, { x: end.x - depth, y: end.y }, end];
  };

  const rankNodes = (nodes, edges) => {
    const index = new Map(nodes.map((node, position) => [node.id, position]));
    const rank = nodes.map(() => 0);
    let roundsLeft = nodes.length;
    let changed = true;
    while (changed && roundsLeft > 0) {
      roundsLeft -= 1;
      changed = false;
      edges.forEach((edge) => {
        const from = index.get(edge.from);
        const to = index.get(edge.to);
        if (from !== undefined && to !== undefined && from < to && rank[to] < rank[from] + 1) {
          rank[to] = rank[from] + 1;
          changed = true;
        }
      });
    }
    return { index, rank };
  };

  const flowDirection = (ctx, props) => {
    const requested = props.direction ?? "auto";
    if (requested !== "auto") {
      return requested;
    }
    return stacked(ctx) ? "vertical" : "horizontal";
  };

  const flowDiagram = (ctx, props, host) => {
    const area = place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const horizontal = flowDirection(ctx, props) === "horizontal";
    const box = make("div", "mo-c-diagram");
    host.append(box);
    const nodes = props.nodes;
    const edges = (props.edges ?? []).filter((edge) => edge.from !== edge.to);
    const { index, rank } = rankNodes(nodes, edges);
    const ranks = Math.max(...rank) + 1;
    const members = Array.from({ length: ranks }, () => []);
    nodes.forEach((node, position) => members[rank[position]].push(position));
    const main = horizontal ? area.width : area.height;
    const cross = horizontal ? area.height : area.width;
    const mainCell = main / ranks;
    const unit = minimumFont();
    const elements = nodes.map((node) => {
      const element = make("div", "mo-c-node");
      element.dataset.moKind = node.kind ?? "process";
      element.append(make("p", "mo-c-node-label", node.label));
      box.append(element);
      return element;
    });
    elements.forEach((element, position) => {
      const peers = members[rank[position]].length;
      const crossCell = cross / peers;
      const width = horizontal
        ? Math.min(mainCell - unit * 2.2, unit * 12)
        : Math.min(crossCell - unit * 1.2, unit * 15);
      element.style.width = `${Math.max(unit * 3, Math.floor(width))}px`;
    });
    fitNodes(box, elements);
    elements.forEach((element, position) => {
      const order = members[rank[position]].indexOf(position);
      const peers = members[rank[position]].length;
      const crossCenter = (cross / peers) * (order + 0.5);
      const mainCenter = mainCell * (rank[position] + 0.5);
      const x = horizontal ? mainCenter : crossCenter;
      const y = horizontal ? crossCenter : mainCenter;
      Object.assign(element.style, {
        left: `${Math.round(x - element.offsetWidth / 2)}px`,
        top: `${Math.round(y - element.offsetHeight / 2)}px`,
      });
    });
    const origin = box.getBoundingClientRect();
    const rects = elements.map((element) => relative(element, origin));
    const start = timeOf(ctx, props.at, 0);
    const step = props.stagger ?? 0.5;
    const times = nodes.map((node, position) =>
      timeOf(ctx, node.at, Math.min(start + rank[position] * step, latest(ctx))),
    );
    elements.forEach((element, position) => {
      timeline.from(
        element,
        { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" },
        times[position],
      );
    });
    edges.forEach((edge) => {
      const from = index.get(edge.from);
      const to = index.get(edge.to);
      if (from === undefined || to === undefined) {
        return;
      }
      const span = rank[to] - rank[from];
      let points = returnCurve(rects[from], rects[to], horizontal, unit * 2.4);
      if (span === 1) {
        points = forwardCurve(rects[from], rects[to], horizontal);
      } else if (span > 1) {
        points = skipCurve(rects[from], rects[to], horizontal, unit * 2.4);
      }
      const layer = edgeLayer(box, points);
      const at = Math.max(times[from], times[to] - 0.3);
      drawEdge(timeline, layer, at, 0.5);
      if (typeof edge.label === "string" && edge.label !== "") {
        const middle = cubicPoint(points, 0.5);
        const label = make("p", "mo-c-edge-label", edge.label);
        box.append(label);
        Object.assign(label.style, {
          left: `${Math.round(middle.x - label.offsetWidth / 2)}px`,
          top: `${Math.round(middle.y - label.offsetHeight / 2)}px`,
        });
        timeline.from(label, { opacity: 0, duration: 0.3, ease: "power1.out" }, at + 0.4);
      }
    });
    return { element: box, timeline };
  };

  const architectureDiagram = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-architecture");
    box.toggleAttribute("data-mo-stacked", stacked(ctx));
    host.append(box);
    const texts = [];
    const byId = new Map();
    const bands = props.layers.map((layer, layerIndex) => {
      const band = make("section", "mo-c-arch-band");
      const label = make("p", "mo-c-arch-label", layer.label);
      const row = make("div", "mo-c-arch-nodes");
      band.append(label, row);
      texts.push(label);
      const nodeElements = layer.nodes.map((node) => {
        const element = make("div", "mo-c-node mo-c-arch-node");
        const text = make("p", "mo-c-node-label", node.label);
        element.append(text);
        row.append(element);
        texts.push(text);
        byId.set(node.id, { element, layer: layerIndex });
        return element;
      });
      box.append(band);
      return { band, nodeElements };
    });
    fitNodes(
      box,
      bands.flatMap(({ nodeElements }) => nodeElements),
      texts.filter((text) => text.classList.contains("mo-c-arch-label")),
      bands.map(({ band }) => band),
    );
    const origin = box.getBoundingClientRect();
    const start = timeOf(ctx, props.at, 0);
    const step = props.stagger ?? 0.5;
    const times = bands.map((_, position) => Math.min(start + position * step, latest(ctx)));
    bands.forEach(({ band }, position) => {
      timeline.from(
        band,
        { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" },
        times[position],
      );
    });
    const unit = minimumFont();
    (props.connections ?? []).forEach((connection) => {
      const from = byId.get(connection.from);
      const to = byId.get(connection.to);
      if (from === undefined || to === undefined || from === to) {
        return;
      }
      const a = relative(from.element, origin);
      const b = relative(to.element, origin);
      let points;
      let direction;
      if (from.layer === to.layer) {
        const leftToRight = a.cx < b.cx;
        points = leftToRight
          ? [
              { x: a.right + EDGE_CLEARANCE, y: a.cy },
              { x: (a.right + b.left) / 2, y: a.cy },
              { x: (a.right + b.left) / 2, y: b.cy },
              { x: b.left - EDGE_CLEARANCE, y: b.cy },
            ]
          : [
              { x: a.left - EDGE_CLEARANCE, y: a.cy },
              { x: (a.left + b.right) / 2, y: a.cy },
              { x: (a.left + b.right) / 2, y: b.cy },
              { x: b.right + EDGE_CLEARANCE, y: b.cy },
            ];
        direction = leftToRight ? "right" : "left";
      } else {
        const down = from.layer < to.layer;
        const startPoint = {
          x: a.cx,
          y: down ? a.bottom + EDGE_CLEARANCE : a.top - EDGE_CLEARANCE,
        };
        const endPoint = { x: b.cx, y: down ? b.top - EDGE_CLEARANCE : b.bottom + EDGE_CLEARANCE };
        const bend = Math.max(unit, Math.abs(endPoint.y - startPoint.y) / 2) * (down ? 1 : -1);
        points = [
          startPoint,
          { x: startPoint.x, y: startPoint.y + bend },
          { x: endPoint.x, y: endPoint.y - bend },
          endPoint,
        ];
        direction = "down";
      }
      const layer = edgeLayer(box, points);
      const at = Math.max(times[from.layer], times[to.layer]) + 0.3;
      if (direction === "down") {
        drawEdge(timeline, layer, at, 0.5);
      } else {
        revealEdge(timeline, layer, at, 0.5, direction);
      }
    });
    return { element: box, timeline };
  };

  const sequenceDiagram = (ctx, props, host) => {
    const area = place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-sequence");
    host.append(box);
    const actors = props.actors;
    const columns = area.width / actors.length;
    const unit = minimumFont();
    const column = new Map(actors.map((actor, position) => [actor.id, position]));
    const heads = actors.map((actor, position) => {
      const head = make("div", "mo-c-node mo-c-sequence-head");
      head.append(make("p", "mo-c-node-label", actor.label));
      head.style.width = `${Math.floor(Math.min(columns - unit, unit * 10))}px`;
      head.style.left = `${Math.round(columns * (position + 0.5))}px`;
      box.append(head);
      return head;
    });
    const messages = props.messages
      .map((message) => ({ message, from: column.get(message.from), to: column.get(message.to) }))
      .filter((entry) => entry.from !== undefined && entry.to !== undefined);
    const labels = messages.map((entry) => {
      const label = make("p", "mo-c-sequence-label", entry.message.label);
      const span =
        entry.from === entry.to ? columns * 0.9 : Math.abs(entry.to - entry.from) * columns - unit;
      label.style.width = `${Math.floor(Math.max(unit * 4, span))}px`;
      box.append(label);
      return label;
    });
    fitNodes(box, heads);
    const texts = [...heads.map((head) => head.firstChild), ...labels];
    const arrowGap = Math.round(unit * 0.5);
    const layoutRows = () => {
      const headHeight = Math.max(...heads.map((head) => head.offsetHeight));
      const rowHeights = labels.map(
        (label, position) =>
          label.offsetHeight +
          arrowGap +
          (messages[position].from === messages[position].to ? unit * 1.6 : unit * 0.9),
      );
      return {
        headHeight,
        rowHeights,
        total: headHeight + unit + rowHeights.reduce((sum, value) => sum + value, 0),
      };
    };
    let measured = layoutRows();
    for (let step = 0; step < MAX_SHRINK_STEPS && measured.total > area.height; step += 1) {
      let changed = false;
      texts.forEach((node) => {
        const size = Number.parseFloat(getComputedStyle(node).fontSize);
        if (size > unit) {
          node.style.fontSize = `${Math.max(unit, Math.floor(size * SHRINK))}px`;
          changed = true;
        }
      });
      if (!changed) {
        break;
      }
      measured = layoutRows();
    }
    const spare = Math.max(0, area.height - measured.total);
    const extra = messages.length > 0 ? Math.min(unit * 2, spare / messages.length) : 0;
    const lines = actors.map((_, position) => {
      const lifeline = make("div", "mo-c-sequence-lifeline");
      Object.assign(lifeline.style, {
        left: `${Math.round(columns * (position + 0.5)) - 1}px`,
        top: `${Math.round(measured.headHeight)}px`,
        height: `${Math.max(0, Math.round(area.height - measured.headHeight))}px`,
      });
      box.prepend(lifeline);
      return lifeline;
    });
    const start = timeOf(ctx, props.at, 0);
    timeline.from(
      heads,
      { opacity: 0, duration: ENTRY_SECONDS, stagger: 0.1, ease: "power1.out" },
      start,
    );
    timeline.fromTo(
      lines,
      { clipPath: "inset(0% 0% 100% 0%)" },
      { clipPath: "inset(0% 0% 0% 0%)", duration: 0.6, ease: "power1.out" },
      start + 0.2,
    );
    let cursor = measured.headHeight + unit;
    let clock = start + 0.6;
    const step = props.stagger ?? 0.6;
    messages.forEach((entry, position) => {
      const label = labels[position];
      const x1 = Math.round(columns * (entry.from + 0.5));
      const x2 = Math.round(columns * (entry.to + 0.5));
      const labelTop = Math.round(cursor + extra / 2);
      const self = entry.from === entry.to;
      const left = self ? x1 + unit * 0.4 : Math.min(x1, x2) + unit / 2;
      Object.assign(label.style, { left: `${Math.round(left)}px`, top: `${labelTop}px` });
      const y = Math.round(labelTop + label.offsetHeight + arrowGap);
      const at = Math.max(clock, timeOf(ctx, entry.message.at, clock));
      const kind = entry.message.kind ?? "call";
      if (self) {
        const reach = unit * 2;
        const loop = edgeLayer(
          box,
          [
            { x: x1 + 6, y },
            { x: x1 + reach, y },
            { x: x1 + reach, y: y + unit * 1.2 },
            { x: x1 + 6, y: y + unit * 1.2 },
          ],
          { dashed: kind === "reply" },
        );
        revealEdge(timeline, loop, at, 0.45, "down");
      } else {
        const towards = x2 > x1 ? 1 : -1;
        const straight = [
          { x: x1 + towards * 6, y },
          { x: (x1 + x2) / 2, y },
          { x: (x1 + x2) / 2, y },
          { x: x2 - towards * 8, y },
        ];
        const arrow = edgeLayer(box, straight, { dashed: kind === "reply" });
        revealEdge(timeline, arrow, at, 0.45, towards > 0 ? "right" : "left");
      }
      timeline.from(label, { opacity: 0, duration: 0.3, ease: "power1.out" }, at + 0.15);
      cursor += measured.rowHeights[position] + extra;
      clock = Math.min(at + step, latest(ctx));
    });
    return { element: box, timeline };
  };

  Object.assign(components, {
    codeBlock,
    terminal,
    flowDiagram,
    architectureDiagram,
    sequenceDiagram,
  });
})();
