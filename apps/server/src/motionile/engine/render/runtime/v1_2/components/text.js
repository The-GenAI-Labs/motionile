(() => {
  "use strict";

  const components = window.Motionile.components;
  const EDGE_PUNCTUATION = /^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu;
  const REGION_GAP = 32;
  const SHRINK = 0.92;
  const MAX_SHRINK_STEPS = 24;
  const SPACING_STEPS = [0.75, 0.55, 0.4];
  const SPOKEN_LOOKAHEAD = 8;
  const WORD_STEP = 0.14;
  const ENTRY_SECONDS = 0.45;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const QUOTE_MARK =
    "M18 6C9 9 4 16 4 26v14h16V24h-8c0-6 3-10 8-12zM42 6c-9 3-14 10-14 20v14h16V24h-8c0-6 3-10 8-12z";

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

  const normalize = (text) => String(text).toLowerCase().replace(EDGE_PUNCTUATION, "");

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

  const splitWords = (text) =>
    String(text)
      .split(/\s+/u)
      .filter((word) => word !== "");

  const latest = (ctx) => Math.max(0, ctx.duration - ENTRY_SECONDS);

  const spokenTimes = (ctx, words, start, step) => {
    const spoken = ctx.words;
    let cursor = spoken.findIndex((word) => word.start >= start - 0.001);
    let previous = start - step;
    if (cursor < 0) {
      cursor = spoken.length;
    }
    return words.map((word) => {
      const needle = normalize(word);
      let found = -1;
      const limit = Math.min(spoken.length, cursor + SPOKEN_LOOKAHEAD);
      for (let index = cursor; index < limit && needle !== ""; index += 1) {
        if (normalize(spoken[index].text) === needle) {
          found = index;
          break;
        }
      }
      if (found >= 0) {
        cursor = found + 1;
        previous = Math.max(spoken[found].start, previous);
      } else {
        previous += step;
      }
      return Math.min(Math.max(start, previous), latest(ctx));
    });
  };

  const staggerTimes = (ctx, count, start, step) =>
    Array.from({ length: count }, (_, index) => Math.min(start + index * step, latest(ctx)));

  const wordTimes = (ctx, words, props, start) =>
    props.sync === "stagger"
      ? staggerTimes(ctx, words.length, start, props.stagger ?? WORD_STEP)
      : spokenTimes(ctx, words, start, props.stagger ?? WORD_STEP);

  const motionFrom = (motion) => {
    if (motion === "pop") {
      return { opacity: 0, scale: 0.6 };
    }
    if (motion === "slide") {
      return { opacity: 0, x: -48 };
    }
    if (motion === "fade") {
      return { opacity: 0 };
    }
    return { opacity: 0, y: 56 };
  };

  const wordSpans = (parent, words, className) =>
    words.map((word, index) => {
      if (index > 0) {
        parent.append(document.createTextNode(" "));
      }
      const span = make("span", className, word);
      parent.append(span);
      return span;
    });

  const kineticText = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-text-box");
    box.dataset.moAlign = props.align ?? "center";
    const line = make("p", "mo-c-kinetic");
    line.dataset.moSize = props.size ?? "title";
    const words = splitWords(props.text);
    const emphasis = new Set((props.emphasis ?? []).map(normalize));
    const spans = wordSpans(line, words, "mo-c-word");
    spans.forEach((span, index) => {
      if (emphasis.has(normalize(words[index]))) {
        span.dataset.moEmphasis = "";
      }
    });
    box.append(line);
    host.append(box);
    fit(box, [line]);
    const times = wordTimes(ctx, words, props, timeOf(ctx, props.at, 0));
    const from = motionFrom(props.motion);
    spans.forEach((span, index) => {
      timeline.from(span, { ...from, duration: ENTRY_SECONDS, ease: "power3.out" }, times[index]);
    });
    return { element: box, timeline };
  };

  const typewriter = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-text-box");
    box.dataset.moAlign = props.align ?? "start";
    const frame = make("div", "mo-c-typewriter");
    frame.dataset.moSize = props.size ?? "subtitle";
    frame.toggleAttribute("data-mo-mono", props.mono === true);
    const ghost = make("p", "mo-c-typewriter-ghost", props.text);
    ghost.setAttribute("aria-hidden", "true");
    const typed = make("p", "mo-c-typewriter-typed");
    const text = make("span", "mo-c-typewriter-text");
    const caret = make("span", "mo-c-typewriter-caret");
    typed.append(text, caret);
    frame.append(ghost, typed);
    box.append(frame);
    host.append(box);
    fit(box, [ghost, typed]);
    const characters = Array.from(String(props.text));
    const start = timeOf(ctx, props.at, 0);
    const room = Math.max(0.2, ctx.duration - start - 0.2);
    const duration = Math.min(characters.length / (props.charactersPerSecond ?? 24), room);
    const state = { count: 0 };
    const show = () => {
      text.textContent = characters.slice(0, Math.floor(state.count + 1e-6)).join("");
    };
    timeline.to(state, { count: characters.length, duration, ease: "none", onUpdate: show }, start);
    if (props.caret === false) {
      caret.remove();
    } else {
      const blinkStart = start + duration;
      const blinks = Math.floor(Math.max(0, ctx.duration - blinkStart) / 0.5);
      if (blinks > 0) {
        timeline.to(
          caret,
          { opacity: 0, duration: 0.5, ease: "steps(1)", repeat: blinks - 1, yoyo: true },
          blinkStart,
        );
      }
    }
    return { element: box, timeline };
  };

  const phraseRange = (words, phrase, used) => {
    const needles = splitWords(phrase).map(normalize);
    for (let start = 0; start + needles.length <= words.length; start += 1) {
      const matches = needles.every(
        (needle, offset) => normalize(words[start + offset]) === needle,
      );
      const free = needles.every((_, offset) => !used.has(start + offset));
      if (matches && free) {
        return [start, start + needles.length];
      }
    }
    return null;
  };

  const markRanges = (words, highlights) => {
    const used = new Set();
    const ranges = [];
    highlights.forEach((highlight, order) => {
      const range = phraseRange(words, highlight.text, used);
      if (range === null) {
        return;
      }
      for (let index = range[0]; index < range[1]; index += 1) {
        used.add(index);
      }
      ranges.push({ start: range[0], end: range[1], order, highlight });
    });
    return ranges.sort((first, second) => first.start - second.start);
  };

  const readToken = (node, name) => getComputedStyle(node).getPropertyValue(name).trim();

  const highlightWords = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("div", "mo-c-text-box");
    box.dataset.moAlign = props.align ?? "center";
    const paragraph = make("p", "mo-c-highlight");
    paragraph.dataset.moSize = props.size ?? "subtitle";
    const style = props.style ?? "marker";
    paragraph.dataset.moStyle = style;
    const words = splitWords(props.text);
    const ranges = markRanges(words, props.highlights ?? []);
    const marks = [];
    let index = 0;
    while (index < words.length) {
      if (index > 0) {
        paragraph.append(document.createTextNode(" "));
      }
      const range = ranges.find((item) => item.start === index);
      if (range === undefined) {
        paragraph.append(make("span", "mo-c-plain", words[index]));
        index += 1;
        continue;
      }
      const mark = make("span", "mo-c-mark", words.slice(range.start, range.end).join(" "));
      paragraph.append(mark);
      marks.push({ mark, range });
      index = range.end;
    }
    box.append(paragraph);
    host.append(box);
    fit(box, [paragraph]);
    const start = timeOf(ctx, props.at, 0);
    timeline.from(
      paragraph,
      { opacity: 0, y: 24, duration: ENTRY_SECONDS, ease: "power2.out" },
      start,
    );
    const spoken = spokenTimes(
      ctx,
      marks.map(({ range }) => words[range.start]),
      start + ENTRY_SECONDS,
      0.6,
    );
    const ink = readToken(host, "--mo-bg");
    marks.forEach(({ mark, range }, position) => {
      const at = timeOf(ctx, range.highlight.at, spoken[position]);
      const sweep = style === "underline" ? "100% 0.14em" : "100% 100%";
      timeline.to(mark, { backgroundSize: sweep, duration: 0.4, ease: "power2.inOut" }, at);
      if (style === "marker") {
        timeline.to(mark, { color: ink, duration: 0.2, ease: "none" }, at + 0.1);
      }
    });
    return { element: box, timeline };
  };

  const quoteMark = () => {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 48 44");
    svg.setAttribute("class", "mo-c-quote-mark");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", QUOTE_MARK);
    svg.append(path);
    return svg;
  };

  const quote = (ctx, props, host) => {
    place(host, ctx, props.region);
    const timeline = window.gsap.timeline();
    const box = make("figure", "mo-c-quote");
    box.dataset.moStyle = props.style ?? "card";
    box.dataset.moAlign = props.align ?? "start";
    const mark = quoteMark();
    const body = make("blockquote", "mo-c-quote-text");
    const words = splitWords(props.text);
    const spans = wordSpans(body, words, "mo-c-word");
    box.append(mark, body);
    const fitted = [body];
    let attribution = null;
    if (typeof props.attribution === "string" && props.attribution !== "") {
      attribution = make("figcaption", "mo-c-quote-by", props.attribution);
      box.append(attribution);
      fitted.push(attribution);
    }
    host.append(box);
    fit(box, fitted);
    const start = timeOf(ctx, props.at, 0);
    timeline.from(box, { opacity: 0, duration: ENTRY_SECONDS, ease: "power2.out" }, start);
    timeline.from(mark, { scale: 0.4, opacity: 0, duration: 0.5, ease: "back.out(2)" }, start);
    const times = wordTimes(ctx, words, props, start + 0.2);
    spans.forEach((span, index) => {
      timeline.from(span, { opacity: 0, y: 20, duration: 0.35, ease: "power2.out" }, times[index]);
    });
    if (attribution !== null) {
      const last = times.length > 0 ? times[times.length - 1] : start;
      timeline.from(
        attribution,
        { opacity: 0, x: -24, duration: ENTRY_SECONDS, ease: "power2.out" },
        Math.min(last + 0.3, latest(ctx)),
      );
    }
    return { element: box, timeline };
  };

  Object.assign(components, { kineticText, typewriter, highlightWords, quote });
})();
