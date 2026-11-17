import type * as contract from "@motionile/api-contract";

export const SCHEMA = "studio-timeline@1";
export const MAX_TRACKS = 20;
export const MAX_CLIPS = 500;
export const MAX_TIMELINE_MS = 30 * 60 * 1000;
export const MAX_SOURCE_MS = 6 * 60 * 60 * 1000;
export const MIN_CLIP_MS = 50;
export const MAX_FADE_MS = 10_000;
export const MIN_TRANSITION_MS = 100;
export const MAX_TRANSITION_MS = 5_000;
export const MAX_TEXT_CHARS = 500;
export const MAX_NAME_CHARS = 120;
export const MAX_TRACK_NAME_CHARS = 60;
export const MIN_SPEED = 0.25;
export const MAX_SPEED = 4;
export const MAX_VOLUME = 2;

const UUID7_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const WHITESPACE_CLASS =
  "[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]";
const PYTHON_WHITESPACE = new RegExp(`^${WHITESPACE_CLASS}+|${WHITESPACE_CLASS}+$`, "gu");

export type AspectName = contract.AspectName;
export type TimelineFps = contract.TimelineFps;
export type TrackKind = contract.TrackKind;
export type ClipKind = contract.ClipKind;
export type AssetKind = "video" | "image" | "audio";
export type TransitionKind = contract.TransitionKind;
export type FontName = contract.FontName;
export type ColorToken = contract.ColorToken;
export type TextAlign = contract.TextAlign;
export type TextBackground = contract.TextBackground;

export interface Transform {
  x: number;
  y: number;
  scale: number;
  rotation: number;
  opacity: number;
}

export interface Filters {
  brightness: number;
  contrast: number;
  saturation: number;
}

export interface TextStyle {
  content: string;
  font: FontName;
  size: number;
  weight: number;
  color: ColorToken;
  align: TextAlign;
  background: TextBackground;
}

export interface Transition {
  kind: TransitionKind;
  durationMs: number;
}

export interface Clip {
  id: string;
  assetId: string | null;
  kind: ClipKind;
  startMs: number;
  durationMs: number;
  inMs: number;
  speed: number;
  volume: number;
  fadeInMs: number;
  fadeOutMs: number;
  transitionIn: Transition | null;
  transform: Transform | null;
  text: TextStyle | null;
  filters: Filters | null;
}

export interface Track {
  id: string;
  kind: TrackKind;
  name: string;
  muted: boolean;
  locked: boolean;
  hidden: boolean;
  clips: Clip[];
}

export interface TimelineDocument {
  schema: typeof SCHEMA;
  name: string;
  fps: TimelineFps;
  aspect: AspectName;
  width: number;
  height: number;
  tracks: Track[];
}

export interface AssetFacts {
  id: string;
  kind: AssetKind;
  durationMs: number | null;
  width: number | null;
  height: number | null;
  hasAudio: boolean;
}

export type AssetCatalog = ReadonlyMap<string, AssetFacts>;

export const STUDIO_OP_ERROR_CODES = [
  "studio_invalid_document",
  "studio_duplicate_id",
  "studio_limit_exceeded",
  "studio_track_not_found",
  "studio_clip_not_found",
  "studio_asset_not_found",
  "studio_track_locked",
  "studio_track_kind_mismatch",
  "studio_clip_kind_mismatch",
  "studio_clip_overlap",
  "studio_source_range_exceeded",
  "studio_trim_out_of_range",
  "studio_split_out_of_range",
  "studio_fade_too_long",
  "studio_property_not_applicable",
  "studio_transition_unsupported",
  "studio_transition_needs_neighbour",
  "studio_transition_too_long",
  "studio_transition_needs_handle",
  "studio_invalid_track_order",
  "studio_transcript_unresolved",
  "studio_transcript_unavailable",
  "studio_empty_change",
] as const;

export type StudioOpErrorCode = (typeof STUDIO_OP_ERROR_CODES)[number];

export class StudioOpError extends Error {
  readonly code: StudioOpErrorCode;
  readonly opIndex: number | null;

  constructor(code: StudioOpErrorCode, message: string, opIndex: number | null = null) {
    super(message);
    this.name = "StudioOpError";
    this.code = code;
    this.opIndex = opIndex;
  }

  at(opIndex: number): StudioOpError {
    return new StudioOpError(this.code, this.message, opIndex);
  }
}

export const CANVAS_SIZES: Readonly<Record<AspectName, readonly [number, number]>> = {
  "16:9": [1920, 1080],
  "9:16": [1080, 1920],
  "1:1": [1080, 1080],
};

export const TRACK_CLIP_KINDS: Readonly<Record<TrackKind, ReadonlySet<ClipKind>>> = {
  video: new Set<ClipKind>(["video", "image", "text"]),
  overlay: new Set<ClipKind>(["video", "image", "text"]),
  audio: new Set<ClipKind>(["audio"]),
  caption: new Set<ClipKind>(["caption"]),
};

const ASSET_CLIP_KINDS: Readonly<Record<ClipKind, AssetKind | null>> = {
  video: "video",
  image: "image",
  audio: "audio",
  text: null,
  caption: null,
};

export const TEXT_CLIP_KINDS: ReadonlySet<ClipKind> = new Set<ClipKind>(["text", "caption"]);
export const TIMED_CLIP_KINDS: ReadonlySet<ClipKind> = new Set<ClipKind>(["video", "audio"]);
export const SOUND_CLIP_KINDS: ReadonlySet<ClipKind> = new Set<ClipKind>(["video", "audio"]);
export const FILTERED_CLIP_KINDS: ReadonlySet<ClipKind> = new Set<ClipKind>(["video", "image"]);

export const DEFAULT_TRANSFORM: Transform = { x: 0.5, y: 0.5, scale: 1, rotation: 0, opacity: 1 };
export const DEFAULT_FILTERS: Filters = { brightness: 0, contrast: 1, saturation: 1 };

export const isMissing = (value: unknown): value is null | undefined =>
  value === null || value === undefined;

export const assetClipKind = (kind: ClipKind): AssetKind | null => ASSET_CLIP_KINDS[kind];

export const roundHalfUp = (value: number): number => Math.floor(value + 0.5);

export const clipEndMs = (clip: Clip): number => clip.startMs + clip.durationMs;

export const sourceEndMs = (clip: Clip): number => clip.inMs + clip.durationMs * clip.speed;

export const canvasSize = (aspect: AspectName): readonly [number, number] => CANVAS_SIZES[aspect];

export const documentDurationMs = (document: TimelineDocument): number =>
  document.tracks.reduce(
    (longest, track) => track.clips.reduce((end, clip) => Math.max(end, clipEndMs(clip)), longest),
    0,
  );

export const clipCount = (document: TimelineDocument): number =>
  document.tracks.reduce((total, track) => total + track.clips.length, 0);

const compareClips = (left: Clip, right: Clip): number => {
  if (left.startMs !== right.startMs) {
    return left.startMs - right.startMs;
  }
  if (left.id === right.id) {
    return 0;
  }
  return left.id < right.id ? -1 : 1;
};

export const sortedClips = (clips: readonly Clip[]): Clip[] => [...clips].sort(compareClips);

type Loose<Shape> = { [Key in keyof Shape]?: Shape[Key] | null | undefined };

export type TransformInput = Loose<Transform>;
export type FiltersInput = Loose<Filters>;
export type TextStyleInput = Loose<Omit<TextStyle, "content">> & { content: string };
export type TransitionInput = Transition;

export interface ClipInput {
  id: string;
  assetId?: string | null | undefined;
  kind: ClipKind;
  startMs: number;
  durationMs: number;
  inMs?: number | undefined;
  speed?: number | undefined;
  volume?: number | undefined;
  fadeInMs?: number | undefined;
  fadeOutMs?: number | undefined;
  transitionIn?: TransitionInput | null | undefined;
  transform?: TransformInput | null | undefined;
  text?: TextStyleInput | null | undefined;
  filters?: FiltersInput | null | undefined;
}

export interface TrackInput {
  id: string;
  kind: TrackKind;
  name: string;
  muted?: boolean | undefined;
  locked?: boolean | undefined;
  hidden?: boolean | undefined;
  clips?: readonly ClipInput[] | undefined;
}

export interface DocumentInput {
  name: string;
  fps?: TimelineFps | undefined;
  aspect?: AspectName | undefined;
  width?: number | undefined;
  height?: number | undefined;
  tracks?: readonly TrackInput[] | undefined;
}

export const normalizeTransform = (input: TransformInput): Transform => ({
  x: input.x ?? DEFAULT_TRANSFORM.x,
  y: input.y ?? DEFAULT_TRANSFORM.y,
  scale: input.scale ?? DEFAULT_TRANSFORM.scale,
  rotation: input.rotation ?? DEFAULT_TRANSFORM.rotation,
  opacity: input.opacity ?? DEFAULT_TRANSFORM.opacity,
});

export const normalizeFilters = (input: FiltersInput): Filters => ({
  brightness: input.brightness ?? DEFAULT_FILTERS.brightness,
  contrast: input.contrast ?? DEFAULT_FILTERS.contrast,
  saturation: input.saturation ?? DEFAULT_FILTERS.saturation,
});

export const normalizeTextStyle = (input: TextStyleInput): TextStyle => ({
  content: input.content,
  font: input.font ?? "sans",
  size: input.size ?? 64,
  weight: input.weight ?? 600,
  color: input.color ?? "text",
  align: input.align ?? "center",
  background: input.background ?? "none",
});

export const normalizeTransition = (input: TransitionInput): Transition => ({
  kind: input.kind,
  durationMs: input.durationMs,
});

export const normalizeClip = (input: ClipInput): Clip => ({
  id: input.id,
  assetId: input.assetId ?? null,
  kind: input.kind,
  startMs: input.startMs,
  durationMs: input.durationMs,
  inMs: input.inMs ?? 0,
  speed: input.speed ?? 1,
  volume: input.volume ?? 1,
  fadeInMs: input.fadeInMs ?? 0,
  fadeOutMs: input.fadeOutMs ?? 0,
  transitionIn: isMissing(input.transitionIn) ? null : normalizeTransition(input.transitionIn),
  transform: isMissing(input.transform) ? null : normalizeTransform(input.transform),
  text: isMissing(input.text) ? null : normalizeTextStyle(input.text),
  filters: isMissing(input.filters) ? null : normalizeFilters(input.filters),
});

export const normalizeTrack = (input: TrackInput): Track => ({
  id: input.id,
  kind: input.kind,
  name: input.name,
  muted: input.muted ?? false,
  locked: input.locked ?? false,
  hidden: input.hidden ?? false,
  clips: (input.clips ?? []).map(normalizeClip),
});

export const normalizeDocument = (input: DocumentInput): TimelineDocument => ({
  schema: SCHEMA,
  name: input.name,
  fps: input.fps ?? 30,
  aspect: input.aspect ?? "16:9",
  width: input.width ?? 1920,
  height: input.height ?? 1080,
  tracks: (input.tracks ?? []).map(normalizeTrack),
});

class SchemaViolation extends Error {}

const violation = (): never => {
  throw new SchemaViolation("the document does not match the schema");
};

const stripped = (value: string, maxChars: number): string => {
  const result = value.replace(PYTHON_WHITESPACE, "");
  const length = Array.from(result).length;
  return length >= 1 && length <= maxChars ? result : violation();
};

const integerIn = (value: number, minimum: number, maximum: number): number =>
  Number.isInteger(value) && value >= minimum && value <= maximum ? value : violation();

const numberIn = (value: number, minimum: number, maximum: number): number =>
  Number.isFinite(value) && value >= minimum && value <= maximum ? value : violation();

const studioId = (value: string): string => (UUID7_PATTERN.test(value) ? value : violation());

const oneOf = <Value extends string | number>(value: Value, allowed: readonly Value[]): Value =>
  allowed.includes(value) ? value : violation();

const ASPECTS: readonly AspectName[] = ["16:9", "9:16", "1:1"];
const FPS_VALUES: readonly TimelineFps[] = [24, 25, 30, 60];
const TRACK_KINDS: readonly TrackKind[] = ["video", "overlay", "audio", "caption"];
const CLIP_KINDS: readonly ClipKind[] = ["video", "image", "audio", "text", "caption"];
const TRANSITION_KINDS: readonly TransitionKind[] = [
  "cut",
  "crossfade",
  "fade_black",
  "slide_left",
  "zoom",
];
const FONTS: readonly FontName[] = ["sans", "mono", "display"];
const COLORS: readonly ColorToken[] = [
  "text",
  "muted",
  "accent",
  "ink",
  "paper",
  "brand",
  "lime",
  "lilac",
  "sky",
  "peach",
  "sun",
];
const ALIGNS: readonly TextAlign[] = ["left", "center", "right"];
const BACKGROUNDS: readonly TextBackground[] = ["none", "box", "outline"];

const validTransition = (transition: Transition): Transition => {
  const kind = oneOf(transition.kind, TRANSITION_KINDS);
  const durationMs = integerIn(transition.durationMs, 0, MAX_TRANSITION_MS);
  if (kind === "cut" && durationMs !== 0) {
    violation();
  }
  if (kind !== "cut" && durationMs < MIN_TRANSITION_MS) {
    violation();
  }
  return { kind, durationMs };
};

const validTransform = (transform: Transform): Transform => ({
  x: numberIn(transform.x, -1, 2),
  y: numberIn(transform.y, -1, 2),
  scale: numberIn(transform.scale, 0.05, 4),
  rotation: numberIn(transform.rotation, -360, 360),
  opacity: numberIn(transform.opacity, 0, 1),
});

const validFilters = (filters: Filters): Filters => ({
  brightness: numberIn(filters.brightness, -1, 1),
  contrast: numberIn(filters.contrast, 0, 2),
  saturation: numberIn(filters.saturation, 0, 3),
});

const validText = (text: TextStyle): TextStyle => {
  const weight = integerIn(text.weight, 100, 900);
  if (weight % 100 !== 0) {
    violation();
  }
  return {
    content: stripped(text.content, MAX_TEXT_CHARS),
    font: oneOf(text.font, FONTS),
    size: integerIn(text.size, 8, 400),
    weight,
    color: oneOf(text.color, COLORS),
    align: oneOf(text.align, ALIGNS),
    background: oneOf(text.background, BACKGROUNDS),
  };
};

export const clipShapeProblem = (clip: Clip): string | null => {
  if (TEXT_CLIP_KINDS.has(clip.kind)) {
    if (clip.assetId !== null) {
      return "text and caption clips have no asset";
    }
    if (clip.text === null) {
      return "text and caption clips need text";
    }
    if (clip.inMs !== 0 || clip.speed !== 1) {
      return "text and caption clips have no source offset or speed";
    }
  } else {
    if (clip.assetId === null) {
      return "this clip needs an asset";
    }
    if (clip.text !== null) {
      return "only text and caption clips carry text";
    }
  }
  if (clip.kind === "image" && (clip.inMs !== 0 || clip.speed !== 1)) {
    return "image clips have no source offset or speed";
  }
  if (clip.kind === "audio" && clip.transform !== null) {
    return "audio clips have no transform";
  }
  if (clip.filters !== null && !FILTERED_CLIP_KINDS.has(clip.kind)) {
    return "only video and image clips have filters";
  }
  if (clip.fadeInMs + clip.fadeOutMs > clip.durationMs) {
    return "the fades are longer than the clip";
  }
  if (clip.transitionIn !== null && TEXT_CLIP_KINDS.has(clip.kind)) {
    return "text and caption clips have no transitions";
  }
  return null;
};

const validClip = (clip: Clip): Clip => {
  const checked: Clip = {
    id: studioId(clip.id),
    assetId: clip.assetId === null ? null : studioId(clip.assetId),
    kind: oneOf(clip.kind, CLIP_KINDS),
    startMs: integerIn(clip.startMs, 0, MAX_TIMELINE_MS),
    durationMs: integerIn(clip.durationMs, MIN_CLIP_MS, MAX_TIMELINE_MS),
    inMs: integerIn(clip.inMs, 0, MAX_SOURCE_MS),
    speed: numberIn(clip.speed, MIN_SPEED, MAX_SPEED),
    volume: numberIn(clip.volume, 0, MAX_VOLUME),
    fadeInMs: integerIn(clip.fadeInMs, 0, MAX_FADE_MS),
    fadeOutMs: integerIn(clip.fadeOutMs, 0, MAX_FADE_MS),
    transitionIn: clip.transitionIn === null ? null : validTransition(clip.transitionIn),
    transform: clip.transform === null ? null : validTransform(clip.transform),
    text: clip.text === null ? null : validText(clip.text),
    filters: clip.filters === null ? null : validFilters(clip.filters),
  };
  return clipShapeProblem(checked) === null ? checked : violation();
};

const validTrack = (track: Track): Track => {
  if (track.clips.length > MAX_CLIPS) {
    violation();
  }
  return {
    id: studioId(track.id),
    kind: oneOf(track.kind, TRACK_KINDS),
    name: stripped(track.name, MAX_TRACK_NAME_CHARS),
    muted: track.muted,
    locked: track.locked,
    hidden: track.hidden,
    clips: track.clips.map(validClip),
  };
};

export const validatedDocument = (document: TimelineDocument): TimelineDocument => {
  try {
    if (document.tracks.length > MAX_TRACKS) {
      violation();
    }
    return {
      schema: SCHEMA,
      name: stripped(document.name, MAX_NAME_CHARS),
      fps: oneOf(document.fps, FPS_VALUES),
      aspect: oneOf(document.aspect, ASPECTS),
      width: integerIn(document.width, 1, 4096),
      height: integerIn(document.height, 1, 4096),
      tracks: document.tracks.map(validTrack),
    };
  } catch (error) {
    if (error instanceof SchemaViolation) {
      throw new StudioOpError("studio_invalid_document", "the edit leaves the timeline invalid");
    }
    throw error;
  }
};

const uniqueIds = (document: TimelineDocument): void => {
  const seen = new Set<string>();
  for (const track of document.tracks) {
    if (seen.has(track.id)) {
      throw new StudioOpError("studio_duplicate_id", `the id ${track.id} is used twice`);
    }
    seen.add(track.id);
    for (const clip of track.clips) {
      if (seen.has(clip.id)) {
        throw new StudioOpError("studio_duplicate_id", `the id ${clip.id} is used twice`);
      }
      seen.add(clip.id);
    }
  }
};

const checkLimits = (document: TimelineDocument): void => {
  if (document.tracks.length > MAX_TRACKS) {
    throw new StudioOpError("studio_limit_exceeded", `a project has at most ${MAX_TRACKS} tracks`);
  }
  if (clipCount(document) > MAX_CLIPS) {
    throw new StudioOpError("studio_limit_exceeded", `a project has at most ${MAX_CLIPS} clips`);
  }
  if (documentDurationMs(document) > MAX_TIMELINE_MS) {
    throw new StudioOpError("studio_limit_exceeded", "a timeline lasts at most 30 minutes");
  }
  const [width, height] = canvasSize(document.aspect);
  if (document.width !== width || document.height !== height) {
    throw new StudioOpError("studio_invalid_document", "the canvas size does not match the aspect");
  }
};

const checkTrackOrder = (track: Track): void => {
  let previous: Clip | null = null;
  for (const clip of track.clips) {
    if (previous !== null) {
      if (compareClips(clip, previous) < 0) {
        throw new StudioOpError("studio_invalid_document", "clips are stored in start order");
      }
      if (clip.startMs < clipEndMs(previous)) {
        throw new StudioOpError(
          "studio_clip_overlap",
          `clip ${clip.id} overlaps clip ${previous.id} on track ${track.id}`,
        );
      }
    }
    previous = clip;
  }
};

const checkClipAgainstAsset = (clip: Clip, assets: AssetCatalog): void => {
  if (clip.assetId === null) {
    return;
  }
  const asset = assets.get(clip.assetId);
  if (asset === undefined) {
    throw new StudioOpError(
      "studio_asset_not_found",
      `asset ${clip.assetId} is not ready in this project`,
    );
  }
  if (assetClipKind(clip.kind) !== asset.kind) {
    throw new StudioOpError(
      "studio_clip_kind_mismatch",
      `a ${clip.kind} clip cannot use a ${asset.kind} asset`,
    );
  }
  if (asset.durationMs !== null && sourceEndMs(clip) > asset.durationMs) {
    throw new StudioOpError(
      "studio_source_range_exceeded",
      `clip ${clip.id} reads past the end of asset ${clip.assetId}`,
    );
  }
};

export const hasTailHandle = (clip: Clip, extraMs: number, assets: AssetCatalog): boolean => {
  if (clip.assetId === null) {
    return false;
  }
  const asset = assets.get(clip.assetId);
  if (asset === undefined) {
    return false;
  }
  if (asset.durationMs === null) {
    return true;
  }
  return clip.inMs + (clip.durationMs + extraMs) * clip.speed <= asset.durationMs;
};

export const transitionProblem = (
  track: Track,
  index: number,
  transition: Transition,
  assets: AssetCatalog,
): StudioOpErrorCode | null => {
  const clip = track.clips[index];
  if (clip === undefined || TEXT_CLIP_KINDS.has(clip.kind)) {
    return "studio_transition_unsupported";
  }
  if (track.kind === "audio" && transition.kind !== "crossfade") {
    return "studio_transition_unsupported";
  }
  const previous = index === 0 ? undefined : track.clips[index - 1];
  if (previous === undefined) {
    return "studio_transition_needs_neighbour";
  }
  if (clipEndMs(previous) !== clip.startMs || TEXT_CLIP_KINDS.has(previous.kind)) {
    return "studio_transition_needs_neighbour";
  }
  if (transition.durationMs > Math.min(previous.durationMs, clip.durationMs)) {
    return "studio_transition_too_long";
  }
  if (!hasTailHandle(previous, transition.durationMs, assets)) {
    return "studio_transition_needs_handle";
  }
  return null;
};

const checkTrack = (track: Track, assets: AssetCatalog): void => {
  const allowed = TRACK_CLIP_KINDS[track.kind];
  for (const clip of track.clips) {
    if (!allowed.has(clip.kind)) {
      throw new StudioOpError(
        "studio_track_kind_mismatch",
        `a ${track.kind} track cannot hold a ${clip.kind} clip`,
      );
    }
    checkClipAgainstAsset(clip, assets);
  }
  checkTrackOrder(track);
  track.clips.forEach((clip, index) => {
    if (clip.transitionIn !== null && clip.transitionIn.kind !== "cut") {
      const problem = transitionProblem(track, index, clip.transitionIn, assets);
      if (problem !== null) {
        throw new StudioOpError(problem, `the transition into clip ${clip.id} is not possible`);
      }
    }
  });
};

export const checkDocument = (
  document: TimelineDocument,
  assets: AssetCatalog,
): TimelineDocument => {
  checkLimits(document);
  uniqueIds(document);
  for (const track of document.tracks) {
    checkTrack(track, assets);
  }
  return document;
};

export const loadDocument = (input: DocumentInput, assets: AssetCatalog): TimelineDocument =>
  checkDocument(validatedDocument(normalizeDocument(input)), assets);
