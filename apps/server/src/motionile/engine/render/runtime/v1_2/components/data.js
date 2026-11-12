(() => {
  "use strict";

  const components = window.Motionile.components;
  const REGION_GAP = 32;
  const SHRINK = 0.92;
  const MAX_SHRINK_STEPS = 24;
  const SPACING_STEPS = [0.75, 0.55, 0.4];
  const ENTRY_SECONDS = 0.5;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const SERIES_TOKENS = ["--mo-accent", "--mo-success", "--mo-secondary", "--mo-danger"];
  const COMPACT_UNITS = [
    [1e12, "T"],
    [1e9, "B"],
    [1e6, "M"],
    [1e3, "K"],
  ];
  const SEGMENT_GAP = 0.006;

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

  const portrait = (ctx) => ctx.stage.width < ctx.stage.height;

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

  const readToken = (node, name) => getComputedStyle(node).getPropertyValue(name).trim();

  const optionalText = (parent, tag, className, value) => {
    if (typeof value !== "string" || value === "") {
      return null;
    }
    const node = make(tag, className, value);
    parent.append(node);
    return node;
  };

  const groupThousands = (digits) => digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");

  const formatValue = (value, format = {}) => {
    let amount = Math.abs(value);
    let unit = "";
    if (format.compact === true) {
      const found = COMPACT_UNITS.find(([size]) => amount >= size);
      if (found !== undefined) {
        amount /= found[0];
        unit = found[1];
      }
    }
    const decimals =
      format.decimals ?? (unit !== "" && amount < 100 && !Number.isInteger(amount) ? 1 : 0);
    const [whole, fraction] = amount.toFixed(decimals).split(".");
    const grouped = format.separator === false ? whole : groupThousands(whole);
    const sign = value < 0 ? "-" : "";
    const tail = fraction === undefined ? "" : `.${fraction}`;
    return `${sign}${format.prefix ?? ""}${grouped}${tail}${unit}${format.suffix ?? ""}`;
  };

  const chartFrame = (host, props) => {
    const box = make("div", "mo-c-chart");
    const title = optionalText(box, "p", "mo-c-chart-title", props.title);
    const plot = make("div", "mo-c-chart-plot");
    box.append(plot);
    host.append(box);
    return { box, title, plot };
  };

  const revealFrom = (horizontal) => (horizontal ? "inset(0% 100% 0% 0%)" : "inset(100% 0% 0% 0%)");

  const barOrientation = (ctx, props) => {
    const requested = props.orientation ?? "auto";
    if (requested !== "auto") {
      return requested;
    }
    if (portrait(ctx) || (stacked(ctx) && props.bars.length > 6)) {
      return "horizontal";
    }
    return "vertical";
  };

  const barChart = (ctx, props, host) => {
    place(host, ctx, props.region);
    const d3 = ctx.library("d3");
    const timeline = window.gsap.timeline();
    const { box, title, plot } = chartFrame(host, props);
    const bars = props.bars;
    const horizontal = barOrientation(ctx, props) === "horizontal";
    plot.dataset.moOrientation = horizontal ? "horizontal" : "vertical";
    const top = props.max ?? (d3.max(bars, (bar) => bar.value) || 1);
    const scale = d3.scaleLinear().domain([0, top]).range([0, 1]).clamp(true);
    const highlighted = bars.some((bar) => bar.highlight === true);
    if (!horizontal) {
      plot.style.gridTemplateColumns = `repeat(${bars.length}, minmax(0, 1fr))`;
    }
    const texts = [];
    const parts = bars.map((bar, index) => {
      const label = make("p", "mo-c-bar-label", bar.label);
      const track = make("div", "mo-c-bar-track");
      track.style.setProperty("--mo-c-share", scale(bar.value).toFixed(5));
      const fill = make("div", "mo-c-bar");
      fill.toggleAttribute("data-mo-highlight", bar.highlight === true);
      fill.toggleAttribute("data-mo-muted", highlighted && bar.highlight !== true);
      const value = make("p", "mo-c-bar-value", formatValue(bar.value, props.format));
      if (!horizontal) {
        label.style.gridColumn = String(index + 1);
        track.style.gridColumn = String(index + 1);
      }
      track.append(fill, value);
      plot.append(label, track);
      texts.push(label, value);
      return { fill, value, track };
    });
    if (horizontal) {
      const widest = Math.max(...parts.map(({ value }) => value.offsetWidth));
      plot.style.setProperty("--mo-c-value-room", `${Math.ceil(widest)}px`);
    }
    fit(
      box,
      [...(title === null ? [] : [title]), ...texts],
      [plot, ...parts.map(({ track }) => track)],
    );
    const start = timeOf(ctx, props.at, 0);
    if (title !== null) {
      timeline.from(title, { opacity: 0, y: 16, duration: 0.4, ease: "power2.out" }, start);
    }
    parts.forEach(({ fill, value }, index) => {
      const at = timeOf(
        ctx,
        bars[index].at,
        Math.min(start + 0.2 + index * (props.stagger ?? 0.12), latest(ctx)),
      );
      timeline.fromTo(
        fill,
        { clipPath: revealFrom(horizontal) },
        { clipPath: "inset(0% 0% 0% 0%)", duration: 0.6, ease: "power3.out" },
        at,
      );
      timeline.from(value, { opacity: 0, duration: 0.3, ease: "power1.out" }, at + 0.45);
    });
    return { element: box, timeline };
  };

  const seriesColor = (host, series, index, highlighted) => {
    if (series.highlight === true) {
      return readToken(host, "--mo-accent");
    }
    if (highlighted) {
      return readToken(host, "--mo-text-muted");
    }
    return readToken(host, SERIES_TOKENS[index % SERIES_TOKENS.length]);
  };

  const spread = (positions, gap, low, high) => {
    const order = positions
      .map((value, index) => ({ value, index }))
      .sort((a, b) => a.value - b.value);
    for (let index = 1; index < order.length; index += 1) {
      order[index].value = Math.max(order[index].value, order[index - 1].value + gap);
    }
    const overflow = order.length > 0 ? order[order.length - 1].value - high : 0;
    if (overflow > 0) {
      order.forEach((item) => {
        item.value -= overflow;
      });
    }
    for (let index = order.length - 2; index >= 0; index -= 1) {
      order[index].value = Math.min(order[index].value, order[index + 1].value - gap);
    }
    const result = new Array(positions.length);
    order.forEach((item) => {
      result[item.index] = Math.max(low, item.value);
    });
    return result;
  };

  const tickCount = (size, spacing) => Math.max(2, Math.min(5, Math.floor(size / spacing)));

  const lineDomain = (d3, props) => {
    const values = props.series.flatMap((series) => series.points);
    const low = props.min ?? Math.min(0, d3.min(values));
    const high = props.max ?? d3.max(values);
    const scale = d3.scaleLinear().domain([low, high === low ? low + 1 : high]);
    return props.min === undefined && props.max === undefined ? scale.nice() : scale;
  };

  const legendFor = (host, series, highlighted) => {
    const legend = make("div", "mo-c-legend");
    const texts = series.map((item, index) => {
      const entry = make("div", "mo-c-legend-item");
      const swatch = make("span", "mo-c-legend-swatch");
      swatch.style.background = seriesColor(host, item, index, highlighted);
      const name = make("span", "mo-c-legend-name", item.name);
      entry.append(swatch, name);
      legend.append(entry);
      return name;
    });
    return { legend, texts };
  };

  const pickLabels = (labels, width, minimumSpacing) => {
    const room = Math.max(2, Math.floor(width / minimumSpacing));
    if (labels.length <= room) {
      return labels.map((text, index) => ({ text, index }));
    }
    const last = labels.length - 1;
    const step = Math.ceil(last / (room - 1));
    const indices = [];
    for (let index = 0; index <= last; index += step) {
      indices.push(index);
    }
    if (indices[indices.length - 1] !== last) {
      if (last - indices[indices.length - 1] < step * 0.6) {
        indices.pop();
      }
      indices.push(last);
    }
    return indices.map((index) => ({ text: labels[index], index }));
  };

  const lineChart = (ctx, props, host) => {
    place(host, ctx, props.region);
    const d3 = ctx.library("d3");
    const timeline = window.gsap.timeline();
    const { box, title, plot } = chartFrame(host, props);
    plot.classList.add("mo-c-line-plot");
    const series = props.series;
    const highlighted = series.some((item) => item.highlight === true);
    const texts = title === null ? [] : [title];
    let legend = null;
    if (series.length > 1) {
      const built = legendFor(host, series, highlighted);
      legend = built.legend;
      box.insertBefore(legend, plot);
      texts.push(...built.texts);
    }
    const axis = make("div", "mo-c-axis-y");
    const area = make("div", "mo-c-line-area");
    const gutter = make("div", "mo-c-line-gutter");
    const under = make("div", "mo-c-axis-x");
    plot.append(axis, area, gutter, under);
    const domain = lineDomain(d3, props);
    const endLabels = series.map((item) => {
      const label = make(
        "p",
        "mo-c-line-end",
        formatValue(item.points[item.points.length - 1], props.format),
      );
      gutter.append(label);
      return label;
    });
    const samples = domain
      .domain()
      .map((value) => make("p", "mo-c-axis-label", formatValue(value, props.format)));
    axis.append(...samples);
    const xLabels = Array.isArray(props.labels) ? props.labels : [];
    if (xLabels.length > 0) {
      under.append(make("p", "mo-c-axis-label", xLabels[0]));
    }
    texts.push(...endLabels);
    fit(box, texts, [plot]);
    axis.style.width = `${Math.ceil(Math.max(...samples.map((sample) => sample.offsetWidth)))}px`;
    gutter.style.width = `${Math.ceil(Math.max(...endLabels.map((label) => label.offsetWidth)))}px`;
    under.style.height = `${Math.ceil(under.offsetHeight)}px`;
    axis.replaceChildren();
    under.replaceChildren();
    plot.dataset.moPlaced = "";
    const width = Math.floor(area.clientWidth);
    const height = Math.floor(area.clientHeight);
    const pad = 8;
    const x = d3
      .scaleLinear()
      .domain([0, Math.max(...series.map((item) => item.points.length)) - 1])
      .range([pad, width - pad]);
    const y = domain.range([height - pad, pad]);
    const svg = svgNode("svg", {
      class: "mo-c-line-svg",
      width,
      height,
      viewBox: `0 0 ${width} ${height}`,
    });
    const ticks = y.ticks(tickCount(height, 90));
    ticks.forEach((tick) => {
      const level = Math.round(y(tick)) + 0.5;
      svg.append(
        svgNode("line", { class: "mo-c-grid-line", x1: 0, x2: width, y1: level, y2: level }),
      );
      const label = make("p", "mo-c-axis-label", formatValue(tick, props.format));
      label.style.top = `${Math.round(y(tick))}px`;
      axis.append(label);
    });
    pickLabels(xLabels, width, 180).forEach(({ text, index }, position, list) => {
      const label = make("p", "mo-c-axis-label", text);
      label.style.left = `${Math.round(x(index))}px`;
      if (position === 0) {
        label.dataset.moEdge = "start";
      } else if (position === list.length - 1) {
        label.dataset.moEdge = "end";
      }
      under.append(label);
    });
    area.append(svg);
    const line = d3
      .line()
      .x((_, index) => x(index))
      .y((value) => y(value))
      .curve(d3.curveMonotoneX);
    const start = timeOf(ctx, props.at, 0);
    const duration = props.duration ?? 1.6;
    const ends = [];
    series.forEach((item, index) => {
      const color = seriesColor(host, item, index, highlighted);
      const path = svgNode("path", { class: "mo-c-series", d: line(item.points), stroke: color });
      svg.append(path);
      const length = path.getTotalLength();
      path.style.strokeDasharray = `${length} ${length + 1}`;
      const begin = start + 0.3 + index * 0.25;
      timeline.fromTo(
        path,
        { strokeDashoffset: length },
        { strokeDashoffset: 0, duration, ease: "power1.inOut" },
        begin,
      );
      const last = item.points.length - 1;
      const dot = svgNode("circle", {
        class: "mo-c-series-dot",
        cx: x(last),
        cy: y(item.points[last]),
        r: 9,
        fill: color,
      });
      svg.append(dot);
      timeline.fromTo(
        dot,
        { opacity: 0 },
        { opacity: 1, duration: 0.25, ease: "none" },
        begin + duration - 0.25,
      );
      ends.push({ y: y(item.points[last]), at: begin + duration });
    });
    const labelHeight = endLabels.length > 0 ? endLabels[0].offsetHeight : 0;
    const placed = spread(
      ends.map((end) => end.y - labelHeight / 2),
      labelHeight,
      0,
      height - labelHeight,
    );
    endLabels.forEach((label, index) => {
      label.style.top = `${Math.round(placed[index])}px`;
      label.style.color = seriesColor(host, series[index], index, highlighted);
      timeline.from(
        label,
        { opacity: 0, x: -12, duration: 0.35, ease: "power2.out" },
        Math.min(ends[index].at, latest(ctx)),
      );
    });
    timeline.from([axis, under], { opacity: 0, duration: 0.4, ease: "power1.out" }, start);
    if (title !== null) {
      timeline.from(title, { opacity: 0, y: 16, duration: 0.4, ease: "power2.out" }, start);
    }
    if (legend !== null) {
      timeline.from(legend, { opacity: 0, duration: 0.4, ease: "power1.out" }, start + 0.15);
    }
    return { element: box, timeline };
  };

  const donutChart = (ctx, props, host) => {
    place(host, ctx, props.region);
    const d3 = ctx.library("d3");
    const timeline = window.gsap.timeline();
    const { box, title, plot } = chartFrame(host, props);
    plot.classList.add("mo-c-donut-plot");
    plot.toggleAttribute("data-mo-stacked", stacked(ctx));
    const segments = props.segments;
    const highlighted = segments.some((segment) => segment.highlight === true);
    const total = d3.sum(segments, (segment) => segment.value) || 1;
    const figure = make("div", "mo-c-donut");
    const legend = make("div", "mo-c-donut-legend");
    plot.append(figure, legend);
    const showPercent = props.showPercent !== false;
    const legendTexts = [];
    const entries = segments.map((segment, index) => {
      const entry = make("div", "mo-c-legend-item");
      const swatch = make("span", "mo-c-legend-swatch");
      const color = seriesColor(host, segment, index, highlighted);
      swatch.style.background = color;
      const name = make("span", "mo-c-legend-name", segment.label);
      const amount = showPercent
        ? `${Math.round((segment.value / total) * 100)}%`
        : formatValue(segment.value, props.format);
      const value = make("span", "mo-c-legend-value", amount);
      entry.append(swatch, name, value);
      legend.append(entry);
      legendTexts.push(name, value);
      return { entry, color };
    });
    fit(box, [...(title === null ? [] : [title]), ...legendTexts], [plot, legend]);
    const size = Math.floor(Math.min(figure.clientWidth, figure.clientHeight));
    const thickness = Math.max(18, Math.round(size * 0.16));
    const radius = (size - thickness) / 2;
    const circumference = 2 * Math.PI * radius;
    const svg = svgNode("svg", {
      class: "mo-c-donut-svg",
      width: size,
      height: size,
      viewBox: `0 0 ${size} ${size}`,
    });
    figure.append(svg);
    const center = size / 2;
    const arcs = d3
      .pie()
      .sort(null)
      .value((segment) => segment.value)(segments);
    const start = timeOf(ctx, props.at, 0);
    const step = Math.min(0.3, 1.2 / segments.length);
    const rings = arcs.map((arc, index) => {
      const share = (arc.endAngle - arc.startAngle) / (2 * Math.PI);
      const length = Math.max(0, share - (segments.length > 1 ? SEGMENT_GAP : 0)) * circumference;
      const ring = svgNode("circle", {
        class: "mo-c-donut-ring",
        cx: center,
        cy: center,
        r: radius,
        stroke: entries[index].color,
        "stroke-width": thickness,
        transform: `rotate(${(arc.startAngle * 180) / Math.PI - 90} ${center} ${center})`,
      });
      ring.style.strokeDasharray = `${length} ${circumference}`;
      svg.append(ring);
      return { ring, length };
    });
    const finish = start + 0.2 + step * (segments.length - 1) + 0.6;
    rings.forEach(({ ring, length }, index) => {
      const at = start + 0.2 + step * index;
      timeline.fromTo(
        ring,
        { strokeDasharray: `0 ${circumference}` },
        { strokeDasharray: `${length} ${circumference}`, duration: 0.6, ease: "power2.out" },
        at,
      );
      timeline.from(
        entries[index].entry,
        { opacity: 0, x: 16, duration: 0.4, ease: "power2.out" },
        at,
      );
    });
    if (typeof props.centerValue === "string" && props.centerValue !== "") {
      const label = make("div", "mo-c-donut-center");
      const hole = Math.max(0, size - 2 * thickness);
      Object.assign(label.style, {
        width: `${Math.floor(hole * 0.68)}px`,
        maxHeight: `${Math.floor(hole * 0.68)}px`,
      });
      const value = make("p", "mo-c-donut-value", props.centerValue);
      label.append(value);
      const caption = optionalText(label, "p", "mo-c-donut-caption", props.centerLabel);
      figure.append(label);
      fit(label, [value, ...(caption === null ? [] : [caption])]);
      timeline.fromTo(
        label,
        { opacity: 0 },
        { opacity: 1, duration: Math.max(0.3, finish - start - 0.3), ease: "none" },
        start + 0.2,
      );
    }
    if (title !== null) {
      timeline.from(title, { opacity: 0, y: 16, duration: 0.4, ease: "power2.out" }, start);
    }
    return { element: box, timeline };
  };

  const counter = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-counter");
    box.dataset.moAlign = props.align ?? "center";
    const number = make("p", "mo-c-counter-value", formatValue(props.to, props.format));
    number.dataset.moSize = props.size ?? "display";
    box.append(number);
    const label = optionalText(box, "p", "mo-c-counter-label", props.label);
    host.append(box);
    fit(box, [number, ...(label === null ? [] : [label])]);
    const from = props.from ?? 0;
    const state = { value: from };
    number.textContent = formatValue(from, props.format);
    const start = timeOf(ctx, props.at, 0);
    const duration = Math.min(props.duration ?? 1.5, Math.max(0.2, ctx.duration - start - 0.1));
    const decimals = props.format?.decimals ?? 0;
    const show = () => {
      const factor = 10 ** decimals;
      const rounded =
        props.format?.compact === true ? state.value : Math.round(state.value * factor) / factor;
      number.textContent = formatValue(rounded, props.format);
    };
    timeline.from(box, { opacity: 0, y: 24, duration: 0.4, ease: "power2.out" }, start);
    timeline.to(state, { value: props.to, duration, ease: "power2.out", onUpdate: show }, start);
    return { element: box, timeline };
  };

  const table = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-table-box");
    const title = optionalText(box, "p", "mo-c-chart-title", props.title);
    const grid = make("div", "mo-c-table");
    grid.setAttribute("role", "table");
    const columns = props.columns;
    const template = `repeat(${columns.length}, minmax(0, 1fr))`;
    const texts = [];
    const header = make("div", "mo-c-table-row mo-c-table-head");
    header.setAttribute("role", "row");
    header.style.gridTemplateColumns = template;
    columns.forEach((column) => {
      const cell = make("div", "mo-c-table-cell", column.label);
      cell.setAttribute("role", "columnheader");
      cell.dataset.moAlign = column.align ?? "start";
      header.append(cell);
      texts.push(cell);
    });
    grid.append(header);
    const rows = props.rows.map((values, index) => {
      const row = make("div", "mo-c-table-row");
      row.setAttribute("role", "row");
      row.style.gridTemplateColumns = template;
      columns.forEach((column, position) => {
        const cell = make("div", "mo-c-table-cell", values[position] ?? "");
        cell.setAttribute("role", "cell");
        cell.dataset.moAlign = column.align ?? "start";
        row.append(cell);
        texts.push(cell);
      });
      if (index === props.highlightRow) {
        row.dataset.moHighlight = "";
      }
      grid.append(row);
      return row;
    });
    box.append(grid);
    host.append(box);
    fit(box, [...(title === null ? [] : [title]), ...texts], [grid]);
    const start = timeOf(ctx, props.at, 0);
    if (title !== null) {
      timeline.from(title, { opacity: 0, y: 16, duration: 0.4, ease: "power2.out" }, start);
    }
    timeline.from(header, { opacity: 0, duration: 0.35, ease: "power1.out" }, start);
    rows.forEach((row, index) => {
      const at = Math.min(start + 0.25 + index * (props.stagger ?? 0.12), latest(ctx));
      timeline.from(row, { opacity: 0, y: 16, duration: 0.4, ease: "power2.out" }, at);
    });
    const marked = rows[props.highlightRow];
    if (marked !== undefined) {
      const mark = make("div", "mo-c-table-mark");
      marked.prepend(mark);
      const defaultAt = Math.min(
        start + 0.25 + rows.length * (props.stagger ?? 0.12) + 0.3,
        latest(ctx),
      );
      timeline.from(
        mark,
        { opacity: 0, duration: 0.35, ease: "power1.out" },
        timeOf(ctx, props.highlightAt, defaultAt),
      );
    }
    return { element: box, timeline };
  };

  const timelineOrientation = (ctx, props) => {
    const requested = props.orientation ?? "auto";
    if (requested !== "auto") {
      return requested;
    }
    return stacked(ctx) ? "vertical" : "horizontal";
  };

  const railSegment = (from, to, thickness, horizontal) => {
    const segment = make("div", "mo-c-timeline-segment");
    const half = Math.floor(thickness / 2);
    const length = Math.max(
      0,
      horizontal
        ? to.x - from.x - from.clearance - to.clearance
        : to.y - from.y - from.clearance - to.clearance,
    );
    Object.assign(
      segment.style,
      horizontal
        ? {
            left: `${from.x + from.clearance}px`,
            top: `${from.y - half}px`,
            width: `${length}px`,
            height: `${thickness}px`,
          }
        : {
            left: `${from.x - half}px`,
            top: `${from.y + from.clearance}px`,
            width: `${thickness}px`,
            height: `${length}px`,
          },
    );
    return segment;
  };

  const timelineComponent = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const horizontal = timelineOrientation(ctx, props) === "horizontal";
    const box = make("div", "mo-c-timeline");
    box.dataset.moOrientation = horizontal ? "horizontal" : "vertical";
    const events = props.events;
    if (horizontal) {
      box.style.gridTemplateColumns = `repeat(${events.length}, minmax(0, 1fr))`;
    }
    const texts = [];
    const items = events.map((event) => {
      const item = make("div", "mo-c-timeline-item");
      const dot = make("span", "mo-c-timeline-dot");
      const copy = make("div", "mo-c-timeline-copy");
      const label = make("p", "mo-c-timeline-label", event.label);
      const title = make("p", "mo-c-timeline-title", event.title);
      copy.append(label, title);
      const body = optionalText(copy, "p", "mo-c-timeline-body", event.body);
      item.append(dot, copy);
      box.append(item);
      const parts = [label, title, ...(body === null ? [] : [body])];
      texts.push(...parts);
      return { item, dot, parts };
    });
    host.append(box);
    fit(
      box,
      texts,
      items.map(({ item }) => item),
    );
    const origin = box.getBoundingClientRect();
    const centers = items.map(({ dot }) => {
      const rect = dot.getBoundingClientRect();
      return {
        x: Math.round(rect.left + rect.width / 2 - origin.left),
        y: Math.round(rect.top + rect.height / 2 - origin.top),
        clearance: Math.ceil(rect.width / 2) + 16,
      };
    });
    const thickness = Math.max(4, Math.round(minimumFont() * 0.16));
    const start = timeOf(ctx, props.at, 0);
    const step = props.stagger ?? 0.4;
    const reveal = 0.35;
    let previous = start;
    items.forEach(({ dot, parts }, index) => {
      const at = Math.max(
        previous + reveal,
        timeOf(ctx, events[index].at, Math.min(start + reveal + index * step, latest(ctx))),
      );
      if (index > 0) {
        const segment = railSegment(centers[index - 1], centers[index], thickness, horizontal);
        box.append(segment);
        timeline.fromTo(
          segment,
          { clipPath: horizontal ? "inset(0% 100% 0% 0%)" : "inset(0% 0% 100% 0%)" },
          {
            clipPath: "inset(0% 0% 0% 0%)",
            duration: Math.max(0.2, at - previous - reveal),
            ease: "none",
          },
          previous,
        );
      }
      timeline.fromTo(
        dot,
        { opacity: 0 },
        { opacity: 1, duration: reveal, ease: "none" },
        at - reveal,
      );
      timeline.from(
        parts,
        { opacity: 0, duration: 0.4, stagger: 0.08, ease: "power1.out" },
        at - 0.15,
      );
      previous = at;
    });
    return { element: box, timeline };
  };

  Object.assign(components, {
    barChart,
    lineChart,
    donutChart,
    counter,
    table,
    timeline: timelineComponent,
  });
})();
