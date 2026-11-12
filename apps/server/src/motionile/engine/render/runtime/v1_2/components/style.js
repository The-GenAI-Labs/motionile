(() => {
  "use strict";

  const components = window.Motionile.components;
  const REGION_GAP = 32;
  const SHRINK = 0.92;
  const MAX_SHRINK_STEPS = 24;
  const ENTRY_SECONDS = 0.4;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const ROUGH_PAD = 24;
  const ARROW_SIZE = 26;
  const TONES = Object.freeze({
    accent: "--mo-accent",
    text: "--mo-text",
    secondary: "--mo-secondary",
  });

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

  const latest = (ctx) => Math.max(0, ctx.duration - ENTRY_SECONDS);

  const shapeBox = (shape, area) => {
    const x = (shape.x ?? 0.25) * area.width;
    const y = (shape.y ?? 0.25) * area.height;
    const width = (shape.width ?? 0.5) * area.width;
    const height = (shape.height ?? 0.5) * area.height;
    return { x, y, width, height };
  };

  const shapePoints = (shape, area, frame) => {
    if (Array.isArray(shape.points) && shape.points.length >= 2) {
      return shape.points.map((point) => [point.x * area.width, point.y * area.height]);
    }
    return [
      [frame.x, frame.y + frame.height / 2],
      [frame.x + frame.width, frame.y + frame.height / 2],
    ];
  };

  const arrowHead = (points) => {
    const [tipX, tipY] = points[points.length - 1];
    const [fromX, fromY] = points[points.length - 2];
    const angle = Math.atan2(tipY - fromY, tipX - fromX);
    return [angle - Math.PI / 7, angle + Math.PI / 7].map((value) => [
      [tipX, tipY],
      [tipX - ARROW_SIZE * Math.cos(value), tipY - ARROW_SIZE * Math.sin(value)],
    ]);
  };

  const drawShape = (rough, shape, area, options) => {
    const frame = shapeBox(shape, area);
    const cx = frame.x + frame.width / 2;
    const cy = frame.y + frame.height / 2;
    if (shape.kind === "rectangle") {
      return {
        nodes: [rough.rectangle(frame.x, frame.y, frame.width, frame.height, options)],
        frame,
      };
    }
    if (shape.kind === "ellipse") {
      return { nodes: [rough.ellipse(cx, cy, frame.width, frame.height, options)], frame };
    }
    if (shape.kind === "circle") {
      const diameter = Math.min(frame.width, frame.height);
      return { nodes: [rough.circle(cx, cy, diameter, options)], frame };
    }
    if (shape.kind === "polygon") {
      return { nodes: [rough.polygon(shapePoints(shape, area, frame), options)], frame };
    }
    if (shape.kind === "check") {
      const points = [
        [frame.x + frame.width * 0.12, frame.y + frame.height * 0.55],
        [frame.x + frame.width * 0.4, frame.y + frame.height * 0.82],
        [frame.x + frame.width * 0.88, frame.y + frame.height * 0.18],
      ];
      return { nodes: [rough.linearPath(points, { ...options, fill: undefined })], frame };
    }
    if (shape.kind === "cross") {
      const line = { ...options, fill: undefined };
      return {
        nodes: [
          rough.line(frame.x, frame.y, frame.x + frame.width, frame.y + frame.height, line),
          rough.line(frame.x + frame.width, frame.y, frame.x, frame.y + frame.height, line),
        ],
        frame,
      };
    }
    const points = shapePoints(shape, area, frame);
    const line = { ...options, fill: undefined };
    const nodes = [rough.linearPath(points, line)];
    if (shape.kind === "arrow") {
      arrowHead(points).forEach(([[x1, y1], [x2, y2]]) =>
        nodes.push(rough.line(x1, y1, x2, y2, line)),
      );
    }
    const xs = points.map((point) => point[0]);
    const ys = points.map((point) => point[1]);
    return {
      nodes,
      frame: {
        x: Math.min(...xs),
        y: Math.min(...ys),
        width: Math.max(...xs) - Math.min(...xs),
        height: Math.max(...ys) - Math.min(...ys),
      },
    };
  };

  const shapeLayer = (box, frame, area) => {
    const left = Math.max(0, Math.floor(frame.x - ROUGH_PAD));
    const top = Math.max(0, Math.floor(frame.y - ROUGH_PAD));
    const right = Math.min(Math.ceil(area.width), Math.ceil(frame.x + frame.width + ROUGH_PAD));
    const bottom = Math.min(Math.ceil(area.height), Math.ceil(frame.y + frame.height + ROUGH_PAD));
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", "mo-c-sketch-layer");
    svg.setAttribute("width", String(right - left));
    svg.setAttribute("height", String(bottom - top));
    svg.setAttribute("viewBox", `${left} ${top} ${right - left} ${bottom - top}`);
    Object.assign(svg.style, { left: `${left}px`, top: `${top}px` });
    box.append(svg);
    return svg;
  };

  const sketchify = (ctx, props, host) => {
    const area = place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-sketch");
    host.append(box);
    const base = document.createElementNS(SVG_NS, "svg");
    base.setAttribute("class", "mo-c-sketch-base");
    base.setAttribute("width", "1");
    base.setAttribute("height", "1");
    box.append(base);
    const rough = ctx.rough(base, props.seed ?? 1);
    const readToken = (name) => getComputedStyle(host).getPropertyValue(name).trim();
    const start = timeOf(ctx, props.at, 0);
    const step = props.stagger ?? 0.4;
    const floor = minimumFont();
    props.shapes.forEach((shape, index) => {
      const color = readToken(TONES[shape.tone ?? "accent"]);
      const options = {
        stroke: color,
        strokeWidth: props.strokeWidth ?? 4,
        roughness: props.roughness ?? 1.2,
        bowing: 1,
        fill: shape.fill === true ? color : undefined,
        fillStyle: "hachure",
        hachureGap: 16,
        fillWeight: Math.max(1, (props.strokeWidth ?? 4) / 2),
      };
      const { nodes, frame } = drawShape(rough, shape, area, options);
      const layer = shapeLayer(box, frame, area);
      nodes.forEach((node) => layer.append(node));
      const at = timeOf(ctx, shape.at, Math.min(start + index * step, latest(ctx)));
      nodes.forEach((node, part) => {
        const head = shape.kind === "arrow" && part > 0;
        const delay = head ? 0.6 : part * 0.3;
        Array.from(node.querySelectorAll("path")).forEach((path) => {
          const length = path.getTotalLength();
          path.style.strokeDasharray = `${length} ${length + 1}`;
          timeline.fromTo(
            path,
            { strokeDashoffset: length },
            { strokeDashoffset: 0, duration: head ? 0.25 : 0.7, ease: "power1.inOut" },
            at + delay,
          );
        });
      });
      if (typeof shape.label === "string" && shape.label !== "") {
        const label = make("p", "mo-c-sketch-label", shape.label);
        label.toggleAttribute("data-mo-filled", shape.fill === true);
        label.style.maxWidth = `${Math.max(floor * 4, Math.floor(frame.width * 0.86))}px`;
        box.append(label);
        for (
          let attempt = 0;
          attempt < MAX_SHRINK_STEPS &&
          label.offsetHeight > Math.max(frame.height * 0.8, floor * 1.4);
          attempt += 1
        ) {
          const size = Number.parseFloat(getComputedStyle(label).fontSize);
          if (size <= floor) {
            break;
          }
          label.style.fontSize = `${Math.max(floor, Math.floor(size * SHRINK))}px`;
        }
        const left = Math.min(
          area.width - label.offsetWidth,
          Math.max(0, frame.x + frame.width / 2 - label.offsetWidth / 2),
        );
        const top = Math.min(
          area.height - label.offsetHeight,
          Math.max(0, frame.y + frame.height / 2 - label.offsetHeight / 2),
        );
        Object.assign(label.style, { left: `${Math.round(left)}px`, top: `${Math.round(top)}px` });
        timeline.from(label, { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" }, at + 0.5);
      }
    });
    return { element: box, timeline };
  };

  Object.assign(components, { sketchify });
})();
