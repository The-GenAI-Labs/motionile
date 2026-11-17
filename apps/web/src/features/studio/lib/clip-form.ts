import type * as contract from "@motionile/api-contract";

import {
  type Clip,
  DEFAULT_FILTERS,
  type Filters,
  TEXT_CLIP_KINDS,
  TIMED_CLIP_KINDS,
  type Transform,
} from "@/features/studio/lib/document";
import { DEFAULT_TRANSITION_MS, type Edit } from "@/features/studio/lib/edits";
import { type PublicOp, sameValue } from "@/features/studio/lib/ops";
import { clipTransform } from "@/features/studio/lib/preview";
import type { ClipFormValues } from "@/features/studio/schemas/inspector.schema";

const MS_PER_SECOND = 1_000;
const PERCENT = 100;

const toSeconds = (ms: number): number => Math.round(ms) / MS_PER_SECOND;
const toMs = (secondsValue: number): number => Math.round(secondsValue * MS_PER_SECOND);
const round = (value: number, places: number): number => {
  const factor = 10 ** places;
  return Math.round(value * factor) / factor;
};

const WEIGHTS = ["100", "200", "300", "400", "500", "600", "700", "800", "900"] as const;

const weightOf = (weight: number): ClipFormValues["weight"] =>
  WEIGHTS.find((item) => item === weight.toString()) ?? "600";

export const clipFormValues = (clip: Clip): ClipFormValues => {
  const transform = clipTransform(clip);
  const filters = clip.filters ?? DEFAULT_FILTERS;
  return {
    startSeconds: toSeconds(clip.startMs),
    durationSeconds: toSeconds(clip.durationMs),
    inSeconds: toSeconds(clip.inMs),
    speed: clip.speed,
    volumePercent: Math.round(clip.volume * PERCENT),
    fadeInSeconds: toSeconds(clip.fadeInMs),
    fadeOutSeconds: toSeconds(clip.fadeOutMs),
    xPercent: round(transform.x * PERCENT, 1),
    yPercent: round(transform.y * PERCENT, 1),
    scalePercent: round(transform.scale * PERCENT, 1),
    rotation: transform.rotation,
    opacityPercent: Math.round(transform.opacity * PERCENT),
    brightness: filters.brightness,
    contrast: filters.contrast,
    saturation: filters.saturation,
    content: clip.text?.content ?? "",
    font: clip.text?.font ?? "sans",
    size: clip.text?.size ?? 64,
    weight: weightOf(clip.text?.weight ?? 600),
    color: clip.text?.color ?? "text",
    align: clip.text?.align ?? "center",
    background: clip.text?.background ?? "none",
    transitionKind: clip.transitionIn?.kind ?? "cut",
    transitionSeconds: toSeconds(clip.transitionIn?.durationMs ?? DEFAULT_TRANSITION_MS),
  };
};

const transformFrom = (values: ClipFormValues): Transform => ({
  x: values.xPercent / PERCENT,
  y: values.yPercent / PERCENT,
  scale: values.scalePercent / PERCENT,
  rotation: values.rotation,
  opacity: values.opacityPercent / PERCENT,
});

const filtersFrom = (values: ClipFormValues): Filters => ({
  brightness: values.brightness,
  contrast: values.contrast,
  saturation: values.saturation,
});

const timingOps = (clip: Clip, values: ClipFormValues): PublicOp[] => {
  const ops: PublicOp[] = [];
  const start = toMs(values.startSeconds);
  const duration = toMs(values.durationSeconds);
  const inMs = toMs(values.inSeconds);
  if (TIMED_CLIP_KINDS.has(clip.kind) && inMs !== clip.inMs) {
    const shift = Math.round((inMs - clip.inMs) / clip.speed);
    ops.push(
      { op: "trim_clip", clipId: clip.id, edge: "start", toMs: Math.max(0, clip.startMs + shift) },
      { op: "move_clip", clipId: clip.id, startMs: clip.startMs },
    );
  }
  if (start !== clip.startMs) {
    ops.push({ op: "move_clip", clipId: clip.id, startMs: start });
  }
  const currentDuration =
    TIMED_CLIP_KINDS.has(clip.kind) && inMs !== clip.inMs
      ? clip.durationMs - Math.round((inMs - clip.inMs) / clip.speed)
      : clip.durationMs;
  if (duration !== currentDuration) {
    ops.push({ op: "trim_clip", clipId: clip.id, edge: "end", toMs: start + duration });
  }
  return ops;
};

const propertyOp = (clip: Clip, values: ClipFormValues): PublicOp | null => {
  const change: contract.SetClipPropertiesOp = { op: "set_clip_properties", clipId: clip.id };
  let changed = false;
  if (TIMED_CLIP_KINDS.has(clip.kind) && values.speed !== clip.speed) {
    change.speed = values.speed;
    changed = true;
  }
  if (
    TIMED_CLIP_KINDS.has(clip.kind) &&
    Math.round(clip.volume * PERCENT) !== values.volumePercent
  ) {
    change.volume = values.volumePercent / PERCENT;
    changed = true;
  }
  if (toMs(values.fadeInSeconds) !== clip.fadeInMs) {
    change.fadeInMs = toMs(values.fadeInSeconds);
    changed = true;
  }
  if (toMs(values.fadeOutSeconds) !== clip.fadeOutMs) {
    change.fadeOutMs = toMs(values.fadeOutSeconds);
    changed = true;
  }
  const before = clipFormValues(clip);
  const transformChanged =
    before.xPercent !== values.xPercent ||
    before.yPercent !== values.yPercent ||
    before.scalePercent !== values.scalePercent ||
    before.rotation !== values.rotation ||
    before.opacityPercent !== values.opacityPercent;
  if (clip.kind !== "audio" && transformChanged) {
    change.transform = transformFrom(values);
    changed = true;
  }
  const filtersChanged =
    before.brightness !== values.brightness ||
    before.contrast !== values.contrast ||
    before.saturation !== values.saturation;
  if ((clip.kind === "video" || clip.kind === "image") && filtersChanged) {
    change.filters = filtersFrom(values);
    changed = true;
  }
  if (TEXT_CLIP_KINDS.has(clip.kind) && clip.text !== null) {
    const text = {
      content: values.content.trim(),
      font: values.font,
      size: values.size,
      weight: Number(values.weight),
      color: values.color,
      align: values.align,
      background: values.background,
    };
    if (text.content !== "" && !sameValue(text, clip.text)) {
      change.text = text;
      changed = true;
    }
  }
  return changed ? change : null;
};

const transitionOp = (clip: Clip, values: ClipFormValues): PublicOp | null => {
  const current = clip.transitionIn;
  if (values.transitionKind === "cut") {
    return current === null ? null : { op: "set_transition", clipId: clip.id, transition: null };
  }
  const durationMs = toMs(values.transitionSeconds);
  if (current?.kind === values.transitionKind && current.durationMs === durationMs) {
    return null;
  }
  return {
    op: "set_transition",
    clipId: clip.id,
    transition: { kind: values.transitionKind, durationMs },
  };
};

export const clipFormEdit = (clip: Clip, values: ClipFormValues): Edit | null => {
  const ops = [...timingOps(clip, values)];
  const property = propertyOp(clip, values);
  if (property !== null) {
    ops.push(property);
  }
  const transition = TEXT_CLIP_KINDS.has(clip.kind) ? null : transitionOp(clip, values);
  if (transition !== null) {
    ops.push(transition);
  }
  return ops.length === 0 ? null : { ops, summary: "Changed clip settings" };
};
