import {
  type Clip,
  clipEndMs,
  MIN_CLIP_MS,
  TEXT_CLIP_KINDS,
  type TimelineDocument,
  type Track,
  TRACK_CLIP_KINDS,
  type TrackKind,
  type TransitionKind,
} from "@/features/studio/lib/document";
import { newPlaceholderId } from "@/features/studio/lib/ids";
import type { PublicOp } from "@/features/studio/lib/ops";
import type { StudioAsset } from "@/features/studio/types/studio.types";

export const DEFAULT_IMAGE_MS = 5_000;
export const DEFAULT_TEXT_MS = 3_000;
export const DEFAULT_TRANSITION_MS = 500;
export const DEFAULT_TITLE = "Your title";

export const trackKindLabels = {
  video: "Video",
  overlay: "Overlay",
  audio: "Audio",
  caption: "Captions",
} as const satisfies Record<TrackKind, string>;

export const transitionLabels = {
  cut: "None",
  crossfade: "Crossfade",
  fade_black: "Fade through black",
  slide_left: "Slide left",
  zoom: "Zoom",
} as const satisfies Record<TransitionKind, string>;

export interface Edit {
  ops: PublicOp[];
  summary: string;
}

const clipKindOf = (asset: StudioAsset): Clip["kind"] => asset.kind;

export const accepts = (track: Track, kind: Clip["kind"]): boolean =>
  TRACK_CLIP_KINDS[track.kind].has(kind);

export const findClip = (
  document: TimelineDocument,
  clipId: string,
): { track: Track; clip: Clip } | null => {
  for (const track of document.tracks) {
    const clip = track.clips.find((item) => item.id === clipId);
    if (clip !== undefined) {
      return { track, clip };
    }
  }
  return null;
};

export const firstFreeStart = (track: Track, fromMs: number, durationMs: number): number => {
  let start = Math.max(0, Math.round(fromMs));
  for (const clip of track.clips) {
    if (clipEndMs(clip) <= start) {
      continue;
    }
    if (clip.startMs >= start + durationMs) {
      break;
    }
    start = clipEndMs(clip);
  }
  return start;
};

const nextTrackName = (document: TimelineDocument, kind: TrackKind): string => {
  const count = document.tracks.filter((track) => track.kind === kind).length + 1;
  return `${trackKindLabels[kind]} ${count.toString()}`;
};

export const addTrackOp = (
  document: TimelineDocument,
  kind: TrackKind,
  id: string = newPlaceholderId(),
  index?: number,
): PublicOp => ({
  op: "add_track",
  track: { id, kind, name: nextTrackName(document, kind) },
  ...(index === undefined ? {} : { index }),
});

const assetClipDuration = (asset: StudioAsset): number =>
  asset.kind === "image"
    ? DEFAULT_IMAGE_MS
    : Math.max(MIN_CLIP_MS, asset.durationMs ?? DEFAULT_IMAGE_MS);

export const addAssetEdit = (
  document: TimelineDocument,
  asset: StudioAsset,
  atMs: number,
  trackId?: string,
): Edit | null => {
  const kind = clipKindOf(asset);
  const durationMs = assetClipDuration(asset);
  const track = document.tracks.find(
    (item) => (trackId === undefined || item.id === trackId) && !item.locked && accepts(item, kind),
  );
  if (track === undefined && trackId !== undefined) {
    return null;
  }
  const targetId = track?.id ?? newPlaceholderId();
  const ops: PublicOp[] =
    track === undefined
      ? [addTrackOp(document, kind === "audio" ? "audio" : "video", targetId)]
      : [];
  const startMs =
    track === undefined ? Math.max(0, Math.round(atMs)) : firstFreeStart(track, atMs, durationMs);
  ops.push({
    op: "add_clip",
    trackId: targetId,
    clip: { id: newPlaceholderId(), assetId: asset.id, kind, startMs, durationMs },
  });
  return { ops, summary: `Added ${asset.label}` };
};

export const addTextEdit = (
  document: TimelineDocument,
  atMs: number,
  content: string = DEFAULT_TITLE,
): Edit => {
  const track = document.tracks.find((item) => item.kind === "overlay" && !item.locked);
  const trackId = track?.id ?? newPlaceholderId();
  const ops: PublicOp[] = track === undefined ? [addTrackOp(document, "overlay", trackId, 0)] : [];
  const startMs =
    track === undefined
      ? Math.max(0, Math.round(atMs))
      : firstFreeStart(track, atMs, DEFAULT_TEXT_MS);
  ops.push({
    op: "add_clip",
    trackId,
    clip: {
      id: newPlaceholderId(),
      kind: "text",
      startMs,
      durationMs: DEFAULT_TEXT_MS,
      text: { content, size: 96, weight: 700 },
    },
  });
  return { ops, summary: "Added a title" };
};

export const splitEdit = (
  document: TimelineDocument,
  clipIds: readonly string[],
  atMs: number,
): Edit | null => {
  const candidates = document.tracks
    .filter((track) => !track.locked)
    .flatMap((track) => track.clips)
    .filter((clip) => clip.startMs + MIN_CLIP_MS <= atMs && atMs <= clipEndMs(clip) - MIN_CLIP_MS);
  const targets =
    clipIds.length === 0 ? candidates : candidates.filter((clip) => clipIds.includes(clip.id));
  if (targets.length === 0) {
    return null;
  }
  return {
    ops: targets.map((clip) => ({
      op: "split_clip",
      clipId: clip.id,
      atMs: Math.round(atMs),
      newClipId: newPlaceholderId(),
    })),
    summary: targets.length === 1 ? "Split a clip" : `Split ${targets.length.toString()} clips`,
  };
};

export const deleteEdit = (clipIds: readonly string[], ripple: boolean): Edit | null =>
  clipIds.length === 0
    ? null
    : {
        ops: [{ op: ripple ? "ripple_delete" : "delete_clips", clipIds: [...clipIds] }],
        summary: `${ripple ? "Ripple deleted" : "Deleted"} ${clipIds.length === 1 ? "a clip" : `${clipIds.length.toString()} clips`}`,
      };

export const nudgeEdit = (
  document: TimelineDocument,
  clipIds: readonly string[],
  deltaMs: number,
): Edit | null => {
  const clips = clipIds
    .map((clipId) => findClip(document, clipId)?.clip)
    .filter((clip): clip is Clip => clip !== undefined)
    .sort((left, right) =>
      deltaMs > 0 ? right.startMs - left.startMs : left.startMs - right.startMs,
    );
  if (clips.length === 0 || deltaMs === 0) {
    return null;
  }
  return {
    ops: clips.map((clip) => ({
      op: "move_clip",
      clipId: clip.id,
      startMs: Math.max(0, clip.startMs + deltaMs),
    })),
    summary: clips.length === 1 ? "Moved a clip" : `Moved ${clips.length.toString()} clips`,
  };
};

export const moveEdit = (clip: Clip, startMs: number, trackId: string | null): Edit => ({
  ops: [
    {
      op: "move_clip",
      clipId: clip.id,
      startMs: Math.max(0, Math.round(startMs)),
      ...(trackId === null ? {} : { trackId }),
    },
  ],
  summary: "Moved a clip",
});

export const trimEdit = (clip: Clip, edge: "start" | "end", toMs: number): Edit => ({
  ops: [{ op: "trim_clip", clipId: clip.id, edge, toMs: Math.max(0, Math.round(toMs)) }],
  summary: edge === "start" ? "Trimmed the start of a clip" : "Trimmed the end of a clip",
});

export const sourceInEdit = (clip: Clip, inMs: number): Edit | null => {
  const deltaTimeline = Math.round((inMs - clip.inMs) / clip.speed);
  if (deltaTimeline === 0) {
    return null;
  }
  const toMs = clip.startMs + deltaTimeline;
  const ops: PublicOp[] =
    toMs < 0
      ? []
      : [
          { op: "trim_clip", clipId: clip.id, edge: "start", toMs },
          { op: "move_clip", clipId: clip.id, startMs: clip.startMs },
        ];
  return ops.length === 0 ? null : { ops, summary: "Changed the source in point" };
};

export const transitionEdit = (
  clip: Clip,
  kind: TransitionKind,
  durationMs: number = DEFAULT_TRANSITION_MS,
): Edit => ({
  ops: [
    {
      op: "set_transition",
      clipId: clip.id,
      transition: kind === "cut" ? null : { kind, durationMs },
    },
  ],
  summary:
    kind === "cut" ? "Removed a transition" : `Added a ${transitionLabels[kind].toLowerCase()}`,
});

export const previousNeighbour = (track: Track, clip: Clip): Clip | undefined => {
  const index = track.clips.findIndex((item) => item.id === clip.id);
  const previous = index > 0 ? track.clips[index - 1] : undefined;
  return previous !== undefined && clipEndMs(previous) === clip.startMs ? previous : undefined;
};

export const canHaveTransition = (track: Track, clip: Clip): boolean =>
  !TEXT_CLIP_KINDS.has(clip.kind) && previousNeighbour(track, clip) !== undefined;

export const clipLabel = (clip: Clip, assets: readonly StudioAsset[]): string => {
  if (clip.text !== null) {
    return clip.text.content;
  }
  return assets.find((asset) => asset.id === clip.assetId)?.label ?? "Media";
};
