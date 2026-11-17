import { type Clip, clipEndMs, type TimelineDocument } from "@/features/studio/lib/document";

export const MIN_PX_PER_SECOND = 4;
export const MAX_PX_PER_SECOND = 400;
export const DEFAULT_PX_PER_SECOND = 60;
export const ZOOM_STEP = 1.25;
export const SNAP_THRESHOLD_PX = 8;
export const NUDGE_MS = 100;
export const LARGE_NUDGE_MS = 1_000;
export const ZOOM_SLIDER_MAX = 100;

const MS_PER_SECOND = 1_000;
const TICK_STEPS_MS = [
  100, 200, 500, 1_000, 2_000, 5_000, 10_000, 15_000, 30_000, 60_000, 120_000, 300_000, 600_000,
];
const MIN_TICK_SPACING_PX = 72;

export const clamp = (value: number, minimum: number, maximum: number): number =>
  Math.min(maximum, Math.max(minimum, value));

export const msToPx = (ms: number, pxPerSecond: number): number =>
  (ms / MS_PER_SECOND) * pxPerSecond;

export const pxToMs = (px: number, pxPerSecond: number): number =>
  Math.round((px / pxPerSecond) * MS_PER_SECOND);

export const clampZoom = (pxPerSecond: number): number =>
  clamp(pxPerSecond, MIN_PX_PER_SECOND, MAX_PX_PER_SECOND);

export const zoomedBy = (pxPerSecond: number, steps: number): number =>
  clampZoom(pxPerSecond * ZOOM_STEP ** steps);

const ZOOM_RANGE = Math.log(MAX_PX_PER_SECOND / MIN_PX_PER_SECOND);

export const zoomToSlider = (pxPerSecond: number): number =>
  Math.round((Math.log(clampZoom(pxPerSecond) / MIN_PX_PER_SECOND) / ZOOM_RANGE) * ZOOM_SLIDER_MAX);

export const sliderToZoom = (value: number): number =>
  clampZoom(
    MIN_PX_PER_SECOND * Math.exp((clamp(value, 0, ZOOM_SLIDER_MAX) / ZOOM_SLIDER_MAX) * ZOOM_RANGE),
  );

export const zoomAround = (
  pxPerSecond: number,
  nextPxPerSecond: number,
  anchorPx: number,
  scrollLeft: number,
): number => {
  const anchorMs = ((scrollLeft + anchorPx) / pxPerSecond) * MS_PER_SECOND;
  return Math.max(0, (anchorMs / MS_PER_SECOND) * nextPxPerSecond - anchorPx);
};

export const frameMs = (fps: number): number => MS_PER_SECOND / fps;

export const frameStep = (ms: number, fps: number, frames: number): number => {
  const frame = Math.round(ms / frameMs(fps)) + frames;
  return Math.max(0, Math.round(frame * frameMs(fps)));
};

export interface SnapOptions {
  playheadMs: number;
  excludeClipIds?: ReadonlySet<string>;
  markers?: readonly number[];
}

export const snapPoints = (document: TimelineDocument, options: SnapOptions): number[] => {
  const points = new Set<number>([0, options.playheadMs, ...(options.markers ?? [])]);
  for (const track of document.tracks) {
    for (const clip of track.clips) {
      if (options.excludeClipIds?.has(clip.id) === true) {
        continue;
      }
      points.add(clip.startMs);
      points.add(clipEndMs(clip));
    }
  }
  return [...points].sort((left, right) => left - right);
};

export const nearestPoint = (
  ms: number,
  points: readonly number[],
  thresholdMs: number,
): number | null => {
  let best: number | null = null;
  let distance = thresholdMs;
  for (const point of points) {
    const gap = Math.abs(point - ms);
    if (gap <= distance) {
      best = point;
      distance = gap;
    }
  }
  return best;
};

export const snapTo = (ms: number, points: readonly number[], thresholdMs: number): number =>
  nearestPoint(ms, points, thresholdMs) ?? ms;

export const snapSpan = (
  startMs: number,
  durationMs: number,
  points: readonly number[],
  thresholdMs: number,
): number => {
  const startCandidate = nearestPoint(startMs, points, thresholdMs);
  const byEnd = nearestPoint(startMs + durationMs, points, thresholdMs);
  const endCandidate = byEnd === null ? null : byEnd - durationMs;
  if (endCandidate === null) {
    return Math.max(0, startCandidate ?? startMs);
  }
  if (startCandidate === null) {
    return Math.max(0, endCandidate);
  }
  return Math.max(
    0,
    Math.abs(startCandidate - startMs) <= Math.abs(endCandidate - startMs)
      ? startCandidate
      : endCandidate,
  );
};

export const snapThresholdMs = (pxPerSecond: number): number =>
  pxToMs(SNAP_THRESHOLD_PX, pxPerSecond);

const firstEndingAfter = (clips: readonly Clip[], fromMs: number): number => {
  let low = 0;
  let high = clips.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    const clip = clips[middle];
    if (clip !== undefined && clipEndMs(clip) <= fromMs) {
      low = middle + 1;
    } else {
      high = middle;
    }
  }
  return low;
};

export const visibleClips = (clips: readonly Clip[], fromMs: number, toMs: number): Clip[] => {
  const visible: Clip[] = [];
  for (let index = firstEndingAfter(clips, fromMs); index < clips.length; index += 1) {
    const clip = clips[index];
    if (clip === undefined || clip.startMs >= toMs) {
      break;
    }
    visible.push(clip);
  }
  return visible;
};

export interface RulerTick {
  ms: number;
  major: boolean;
}

export const tickStepMs = (pxPerSecond: number): number =>
  TICK_STEPS_MS.find((step) => msToPx(step, pxPerSecond) >= MIN_TICK_SPACING_PX) ??
  TICK_STEPS_MS[TICK_STEPS_MS.length - 1] ??
  MS_PER_SECOND;

export const rulerTicks = (fromMs: number, toMs: number, pxPerSecond: number): RulerTick[] => {
  const step = tickStepMs(pxPerSecond);
  const ticks: RulerTick[] = [];
  for (let ms = Math.floor(Math.max(0, fromMs) / step) * step; ms <= toMs; ms += step) {
    ticks.push({ ms, major: ms % (step * 5) === 0 });
  }
  return ticks;
};

export const clipAt = (clips: readonly Clip[], ms: number): Clip | undefined =>
  clips.find((clip) => clip.startMs <= ms && ms < clipEndMs(clip));

export const neighbourOf = (
  document: TimelineDocument,
  clipId: string,
  direction: 1 | -1,
): Clip | undefined => {
  const ordered = document.tracks
    .flatMap((track) => track.clips)
    .sort((left, right) => left.startMs - right.startMs || (left.id < right.id ? -1 : 1));
  const index = ordered.findIndex((clip) => clip.id === clipId);
  return index === -1 ? undefined : ordered[index + direction];
};
