(() => {
  "use strict";

  const components = window.Motionile.components;
  const REGION_GAP = 32;
  const SHRINK = 0.92;
  const MAX_SHRINK_STEPS = 24;
  const SPACING_STEPS = [0.75, 0.55, 0.4];
  const ENTRY_SECONDS = 0.45;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const SCRIPT_SCALE = 1.2;
  const SAMPLES = 240;
  const VALUE_LIMIT = 1e6;
  const CURVE_TOKENS = ["--mo-accent", "--mo-success", "--mo-secondary"];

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

  const fit = (box, nodes, containers = [], floor = minimumFont()) => {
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

  const equation = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-equation");
    box.dataset.moAlign = props.align ?? "center";
    box.dataset.moSize = props.size ?? "title";
    const rows = props.lines.map((line) => {
      const row = make("div", "mo-c-equation-line");
      const math = ctx.katex(line.tex, { displayMode: true });
      row.append(math);
      let note = null;
      if (typeof line.note === "string" && line.note !== "") {
        note = make("p", "mo-c-equation-note", line.note);
        row.append(note);
      }
      box.append(row);
      return { row, math, note, line };
    });
    host.append(box);
    const floor = minimumFont();
    fit(
      box,
      rows.map(({ math }) => math),
      rows.map(({ row }) => row),
      Math.ceil(floor * SCRIPT_SCALE),
    );
    fit(
      box,
      rows.flatMap(({ note }) => (note === null ? [] : [note])),
      rows.map(({ row }) => row),
      floor,
    );
    const start = timeOf(ctx, props.at, 0);
    const step = props.stagger ?? 0.8;
    rows.forEach(({ row, note, line }, index) => {
      const at = timeOf(ctx, line.at, Math.min(start + index * step, latest(ctx)));
      timeline.from(
        row.firstChild,
        { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" },
        at,
      );
      if (note !== null) {
        timeline.from(
          note,
          { opacity: 0, duration: ENTRY_SECONDS, ease: "power1.out" },
          Math.min(at + 0.3, latest(ctx)),
        );
      }
    });
    return { element: box, timeline };
  };

  const evaluate = (curve, x) => {
    if (curve.kind === "polynomial") {
      return (curve.coefficients ?? [0]).reduce(
        (sum, coefficient, power) => sum + coefficient * x ** power,
        0,
      );
    }
    const a = curve.a ?? 1;
    const inner = (curve.b ?? 1) * x + (curve.c ?? 0);
    const d = curve.d ?? 0;
    if (curve.kind === "sine") {
      return a * Math.sin(inner) + d;
    }
    if (curve.kind === "cosine") {
      return a * Math.cos(inner) + d;
    }
    if (curve.kind === "exponential") {
      return a * Math.exp(inner) + d;
    }
    if (curve.kind === "logarithm") {
      return inner > 0 ? a * Math.log(inner) + d : Number.NaN;
    }
    return a * Math.abs(inner) + d;
  };

  const sample = (curve, low, high) =>
    Array.from({ length: SAMPLES + 1 }, (_, index) => {
      const x = low + ((high - low) * index) / SAMPLES;
      const y = evaluate(curve, x);
      return { x, y: Number.isFinite(y) && Math.abs(y) <= VALUE_LIMIT ? y : Number.NaN };
    });

  const yDomain = (props, samples) => {
    if (props.y !== undefined && props.y.max > props.y.min) {
      return [props.y.min, props.y.max];
    }
    const values = samples
      .flat()
      .map((point) => point.y)
      .filter(Number.isFinite);
    (props.points ?? []).forEach((point) => values.push(point.y));
    if (values.length === 0) {
      return [-1, 1];
    }
    const low = Math.min(...values);
    const high = Math.max(...values);
    const pad = (high - low || 1) * 0.08;
    return [low - pad, high + pad];
  };

  const formatTick = (value) => {
    const rounded = Math.round(value * 1000) / 1000;
    return Object.is(rounded, -0) ? "0" : String(rounded);
  };

  const graphPlot = (ctx, props, host) => {
    place(host, ctx, props.region);
    const d3 = ctx.library("d3");
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-chart");
    const title =
      typeof props.title === "string" && props.title !== ""
        ? make("p", "mo-c-chart-title", props.title)
        : null;
    if (title !== null) {
      box.append(title);
    }
    const plot = make("div", "mo-c-chart-plot mo-c-line-plot");
    const axis = make("div", "mo-c-axis-y");
    const area = make("div", "mo-c-line-area");
    const gutter = make("div", "mo-c-line-gutter");
    const under = make("div", "mo-c-axis-x");
    plot.append(axis, area, gutter, under);
    box.append(plot);
    host.append(box);
    const xLow = props.x !== undefined && props.x.max > props.x.min ? props.x.min : -5;
    const xHigh = props.x !== undefined && props.x.max > props.x.min ? props.x.max : 5;
    const samples = props.curves.map((curve) => sample(curve, xLow, xHigh));
    const [yLow, yHigh] = yDomain(props, samples);
    const curveLabels = props.curves.map((curve) =>
      typeof curve.label === "string" && curve.label !== ""
        ? make("p", "mo-c-line-end", curve.label)
        : null,
    );
    curveLabels.forEach((label) => {
      if (label !== null) {
        gutter.append(label);
      }
    });
    const samplesText = [formatTick(yLow), formatTick(yHigh)].map((text) =>
      make("p", "mo-c-axis-label", text),
    );
    axis.append(...samplesText);
    under.append(make("p", "mo-c-axis-label", formatTick(xLow)));
    fit(
      box,
      [...(title === null ? [] : [title]), ...curveLabels.filter((label) => label !== null)],
      [plot],
    );
    axis.style.width = `${Math.ceil(Math.max(...samplesText.map((node) => node.offsetWidth)))}px`;
    gutter.style.width = `${Math.ceil(Math.max(0, ...curveLabels.map((label) => (label === null ? 0 : label.offsetWidth))))}px`;
    under.style.height = `${Math.ceil(under.offsetHeight)}px`;
    axis.replaceChildren();
    under.replaceChildren();
    plot.dataset.moPlaced = "";
    const width = Math.floor(area.clientWidth);
    const height = Math.floor(area.clientHeight);
    const x = d3.scaleLinear().domain([xLow, xHigh]).range([0, width]);
    const y = d3.scaleLinear().domain([yLow, yHigh]).range([height, 0]);
    const base = svgNode("svg", {
      class: "mo-c-line-svg",
      width,
      height,
      viewBox: `0 0 ${width} ${height}`,
    });
    const crisp = (value) => Math.round(value) + 0.5;
    if (props.grid !== false) {
      y.ticks(Math.max(2, Math.min(6, Math.floor(height / 90)))).forEach((tick) => {
        base.append(
          svgNode("line", {
            class: "mo-c-grid-line",
            x1: 0,
            x2: width,
            y1: crisp(y(tick)),
            y2: crisp(y(tick)),
          }),
        );
      });
      x.ticks(Math.max(2, Math.min(10, Math.floor(width / 140)))).forEach((tick) => {
        base.append(
          svgNode("line", {
            class: "mo-c-grid-line",
            y1: 0,
            y2: height,
            x1: crisp(x(tick)),
            x2: crisp(x(tick)),
          }),
        );
      });
    }
    if (yLow < 0 && yHigh > 0) {
      base.append(
        svgNode("line", {
          class: "mo-c-plot-axis",
          x1: 0,
          x2: width,
          y1: crisp(y(0)),
          y2: crisp(y(0)),
        }),
      );
    }
    if (xLow < 0 && xHigh > 0) {
      base.append(
        svgNode("line", {
          class: "mo-c-plot-axis",
          y1: 0,
          y2: height,
          x1: crisp(x(0)),
          x2: crisp(x(0)),
        }),
      );
    }
    area.append(base);
    y.ticks(Math.max(2, Math.min(5, Math.floor(height / 90)))).forEach((tick) => {
      const label = make("p", "mo-c-axis-label", formatTick(tick));
      label.style.top = `${Math.round(y(tick))}px`;
      axis.append(label);
    });
    const xTicks = x.ticks(Math.max(2, Math.min(8, Math.floor(width / 160))));
    xTicks.forEach((tick, position) => {
      const label = make("p", "mo-c-axis-label", formatTick(tick));
      label.style.left = `${Math.round(x(tick))}px`;
      if (position === 0 && x(tick) < 40) {
        label.dataset.moEdge = "start";
      } else if (position === xTicks.length - 1 && x(tick) > width - 40) {
        label.dataset.moEdge = "end";
      }
      under.append(label);
    });
    const highlighted = props.curves.some((curve) => curve.highlight === true);
    const start = timeOf(ctx, props.at, 0);
    const duration = props.duration ?? 1.4;
    const line = d3
      .line()
      .defined(
        (point) =>
          Number.isFinite(point.y) &&
          point.y >= yLow - (yHigh - yLow) &&
          point.y <= yHigh + (yHigh - yLow),
      )
      .x((point) => x(point.x))
      .y((point) => y(point.y));
    const readToken = (name) => getComputedStyle(host).getPropertyValue(name).trim();
    let finish = start;
    props.curves.forEach((curve, index) => {
      const color =
        curve.highlight === true
          ? readToken("--mo-accent")
          : highlighted
            ? readToken("--mo-text-muted")
            : readToken(CURVE_TOKENS[index % CURVE_TOKENS.length]);
      const layer = svgNode("svg", {
        class: "mo-c-plot-curve",
        width,
        height,
        viewBox: `0 0 ${width} ${height}`,
      });
      const path = svgNode("path", {
        class: "mo-c-series",
        d: line(samples[index]) ?? "",
        stroke: color,
      });
      layer.append(path);
      area.append(layer);
      const length = path.getTotalLength();
      path.style.strokeDasharray = `${length} ${length + 1}`;
      const at = start + 0.3 + index * 0.4;
      timeline.fromTo(
        path,
        { strokeDashoffset: length },
        { strokeDashoffset: 0, duration, ease: "power1.inOut" },
        at,
      );
      finish = Math.max(finish, at + duration);
      const label = curveLabels[index];
      const visible = samples[index].filter(
        (point) => Number.isFinite(point.y) && point.y >= yLow && point.y <= yHigh,
      );
      if (label !== null && visible.length > 0) {
        const last = visible[visible.length - 1];
        label.style.top = `${Math.round(Math.min(height - label.offsetHeight, Math.max(0, y(last.y) - label.offsetHeight / 2)))}px`;
        label.style.color = color;
        timeline.from(
          label,
          { opacity: 0, duration: 0.35, ease: "power1.out" },
          Math.min(at + duration, latest(ctx)),
        );
      }
    });
    (props.points ?? []).forEach((point, index) => {
      if (point.x < xLow || point.x > xHigh || point.y < yLow || point.y > yHigh) {
        return;
      }
      const marker = make("div", "mo-c-plot-point");
      Object.assign(marker.style, {
        left: `${Math.round(x(point.x))}px`,
        top: `${Math.round(y(point.y))}px`,
      });
      area.append(marker);
      const at = Math.min(finish + index * 0.2, latest(ctx));
      timeline.from(marker, { opacity: 0, duration: 0.3, ease: "power1.out" }, at);
      if (typeof point.label === "string" && point.label !== "") {
        const label = make("p", "mo-c-plot-point-label", point.label);
        area.append(label);
        const left = Math.min(
          width - label.offsetWidth,
          Math.max(0, x(point.x) + minimumFont() * 0.5),
        );
        const top = Math.max(0, y(point.y) - label.offsetHeight - minimumFont() * 0.3);
        Object.assign(label.style, { left: `${Math.round(left)}px`, top: `${Math.round(top)}px` });
        timeline.from(label, { opacity: 0, duration: 0.3, ease: "power1.out" }, at + 0.1);
      }
    });
    timeline.from([axis, under], { opacity: 0, duration: 0.4, ease: "power1.out" }, start);
    if (title !== null) {
      timeline.from(title, { opacity: 0, duration: 0.4, ease: "power1.out" }, start);
    }
    return { element: box, timeline };
  };

  Object.assign(components, { equation, graphPlot });
})();
