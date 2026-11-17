import {
  type Clip,
  clipEndMs,
  type ColorToken,
  DEFAULT_TRANSFORM,
  type FontName,
  type TextAlign,
  type TimelineDocument,
  type Track,
  type Transform,
} from "@/features/studio/lib/document";

const MS_PER_SECOND = 1_000;
const REFERENCE_SIDE = 1080;
const CAPTION_TRANSFORM: Transform = { ...DEFAULT_TRANSFORM, y: 0.85 };

export const colorClasses = {
  text: "text-foreground",
  muted: "text-muted-foreground",
  accent: "text-primary",
  ink: "text-ink",
  paper: "text-paper",
  brand: "text-brand",
  lime: "text-tint-lime",
  lilac: "text-tint-lilac",
  sky: "text-tint-sky",
  peach: "text-tint-peach",
  sun: "text-tint-sun",
} as const satisfies Record<ColorToken, string>;

export const fontClasses = {
  sans: "font-sans",
  mono: "font-mono",
  display: "font-sans tracking-tight",
} as const satisfies Record<FontName, string>;

export const anchorTranslate = {
  left: "translate(0, -50%)",
  center: "translate(-50%, -50%)",
  right: "translate(-100%, -50%)",
} as const satisfies Record<TextAlign, string>;

export const textAlignClasses = {
  left: "text-left",
  center: "text-center",
  right: "text-right",
} as const satisfies Record<TextAlign, string>;

export interface StageSize {
  width: number;
  height: number;
}

export const fitStage = (
  available: StageSize,
  canvas: { width: number; height: number },
): StageSize => {
  if (available.width <= 0 || available.height <= 0) {
    return { width: 0, height: 0 };
  }
  const scale = Math.min(available.width / canvas.width, available.height / canvas.height);
  return { width: Math.floor(canvas.width * scale), height: Math.floor(canvas.height * scale) };
};

export const activeClip = (track: Track, ms: number): Clip | undefined =>
  track.clips.find((clip) => clip.startMs <= ms && ms < clipEndMs(clip));

export const mediaSeconds = (clip: Clip, ms: number): number =>
  (clip.inMs + Math.max(0, ms - clip.startMs) * clip.speed) / MS_PER_SECOND;

export const fadeFactor = (clip: Clip, ms: number): number => {
  const elapsed = ms - clip.startMs;
  const remaining = clipEndMs(clip) - ms;
  const fadeIn = clip.fadeInMs > 0 ? Math.min(1, Math.max(0, elapsed / clip.fadeInMs)) : 1;
  const fadeOut = clip.fadeOutMs > 0 ? Math.min(1, Math.max(0, remaining / clip.fadeOutMs)) : 1;
  return fadeIn * fadeOut;
};

export const transitionFactor = (clip: Clip, ms: number): number => {
  const transition = clip.transitionIn;
  if (transition === null || transition.kind === "cut" || transition.durationMs === 0) {
    return 1;
  }
  return Math.min(1, Math.max(0, (ms - clip.startMs) / transition.durationMs));
};

export const visualLayers = (document: TimelineDocument): Track[] =>
  [...document.tracks].reverse().filter((track) => track.kind !== "audio");

export const soundTracks = (document: TimelineDocument): Track[] =>
  document.tracks.filter((track) => track.kind === "audio");

export const clipTransform = (clip: Clip): Transform =>
  clip.transform ?? (clip.kind === "caption" ? CAPTION_TRANSFORM : DEFAULT_TRANSFORM);

export const textPixelSize = (size: number, stage: StageSize, scale: number): number =>
  Math.max(1, (size * Math.min(stage.width, stage.height) * scale) / REFERENCE_SIDE);

export const cssFilter = (clip: Clip): string | undefined => {
  const filters = clip.filters;
  if (filters === null) {
    return undefined;
  }
  return `brightness(${(1 + filters.brightness).toString()}) contrast(${filters.contrast.toString()}) saturate(${filters.saturation.toString()})`;
};

export const mediaVolume = (clip: Clip, ms: number): number =>
  Math.min(1, Math.max(0, clip.volume * fadeFactor(clip, ms)));

export const DRIFT_TOLERANCE_SECONDS = 0.15;
