import type * as contract from "@motionile/api-contract";

import {
  type AssetCatalog,
  canvasSize,
  checkDocument,
  type Clip,
  clipEndMs,
  isMissing,
  MAX_TRACKS,
  MIN_CLIP_MS,
  normalizeClip,
  normalizeFilters,
  normalizeTextStyle,
  normalizeTransform,
  normalizeTransition,
  sortedClips,
  SOUND_CLIP_KINDS,
  StudioOpError,
  TEXT_CLIP_KINDS,
  TIMED_CLIP_KINDS,
  type TimelineDocument,
  type Track,
  transitionProblem,
  validatedDocument,
} from "@/features/studio/lib/document";

export const CAPTION_TRACK_NAME = "Captions";

export type PublicOp = contract.PublicOp;
export type StoredOp = contract.StoredOp;

const missingId = (): StudioOpError =>
  new StudioOpError("studio_invalid_document", "new items need an id before they are applied");

const locateTrack = (document: TimelineDocument, trackId: string): number => {
  const index = document.tracks.findIndex((track) => track.id === trackId);
  if (index === -1) {
    throw new StudioOpError("studio_track_not_found", `track ${trackId} does not exist`);
  }
  return index;
};

export const locateClip = (document: TimelineDocument, clipId: string): [number, Clip] => {
  for (const [index, track] of document.tracks.entries()) {
    const clip = track.clips.find((item) => item.id === clipId);
    if (clip !== undefined) {
      return [index, clip];
    }
  }
  throw new StudioOpError("studio_clip_not_found", `clip ${clipId} does not exist`);
};

const trackAt = (document: TimelineDocument, index: number): Track => {
  const track = document.tracks[index];
  if (track === undefined) {
    throw new StudioOpError("studio_track_not_found", "the track does not exist");
  }
  return track;
};

const unlocked = (track: Track): Track => {
  if (track.locked) {
    throw new StudioOpError("studio_track_locked", `track ${track.id} is locked`);
  }
  return track;
};

const withTracks = (document: TimelineDocument, tracks: readonly Track[]): TimelineDocument => ({
  ...document,
  tracks: [...tracks],
});

const replaced = (document: TimelineDocument, index: number, track: Track): TimelineDocument =>
  withTracks(
    document,
    document.tracks.map((item, position) => (position === index ? track : item)),
  );

const withClips = (track: Track, clips: readonly Clip[]): Track => ({
  ...track,
  clips: sortedClips(clips),
});

const withoutClip = (track: Track, clipId: string): Track =>
  withClips(
    track,
    track.clips.filter((clip) => clip.id !== clipId),
  );

const withClip = (track: Track, clip: Clip): Track =>
  withClips(track, [...track.clips.filter((item) => item.id !== clip.id), clip]);

const clampedFades = (fadeIn: number, fadeOut: number, duration: number): [number, number] => {
  const first = Math.min(fadeIn, duration);
  return [first, Math.min(fadeOut, duration - first)];
};

const addClip = (document: TimelineDocument, op: contract.AddClipOp): TimelineDocument => {
  const index = locateTrack(document, op.trackId);
  const track = unlocked(trackAt(document, index));
  const id = op.clip.id;
  if (isMissing(id)) {
    throw missingId();
  }
  return replaced(document, index, withClip(track, normalizeClip({ ...op.clip, id })));
};

const moveClip = (document: TimelineDocument, op: contract.MoveClipOp): TimelineDocument => {
  const [sourceIndex, clip] = locateClip(document, op.clipId);
  unlocked(trackAt(document, sourceIndex));
  const targetIndex = isMissing(op.trackId) ? sourceIndex : locateTrack(document, op.trackId);
  unlocked(trackAt(document, targetIndex));
  let moved: Clip = { ...clip, startMs: op.startMs };
  if (targetIndex !== sourceIndex || moved.startMs !== clip.startMs) {
    moved = { ...moved, transitionIn: null };
  }
  const without = replaced(
    document,
    sourceIndex,
    withoutClip(trackAt(document, sourceIndex), clip.id),
  );
  return replaced(without, targetIndex, withClip(trackAt(without, targetIndex), moved));
};

const sourceShift = (clip: Clip, timelineMs: number): number =>
  TIMED_CLIP_KINDS.has(clip.kind) ? Math.floor(timelineMs * clip.speed + 0.5) : 0;

const trimClip = (document: TimelineDocument, op: contract.TrimClipOp): TimelineDocument => {
  const [index, clip] = locateClip(document, op.clipId);
  const track = unlocked(trackAt(document, index));
  let trimmed: Clip;
  if (op.edge === "start") {
    if (op.toMs > clipEndMs(clip) - MIN_CLIP_MS) {
      throw new StudioOpError("studio_trim_out_of_range", "the clip would become too short");
    }
    const inMs = clip.inMs + sourceShift(clip, op.toMs - clip.startMs);
    if (inMs < 0) {
      throw new StudioOpError(
        "studio_trim_out_of_range",
        "the clip cannot start before its source",
      );
    }
    const duration = clipEndMs(clip) - op.toMs;
    const [fadeIn, fadeOut] = clampedFades(clip.fadeInMs, clip.fadeOutMs, duration);
    trimmed = {
      ...clip,
      startMs: op.toMs,
      inMs,
      durationMs: duration,
      fadeInMs: fadeIn,
      fadeOutMs: fadeOut,
      transitionIn: op.toMs !== clip.startMs ? null : clip.transitionIn,
    };
  } else {
    const duration = op.toMs - clip.startMs;
    if (duration < MIN_CLIP_MS) {
      throw new StudioOpError("studio_trim_out_of_range", "the clip would become too short");
    }
    const [fadeIn, fadeOut] = clampedFades(clip.fadeInMs, clip.fadeOutMs, duration);
    trimmed = { ...clip, durationMs: duration, fadeInMs: fadeIn, fadeOutMs: fadeOut };
  }
  return replaced(document, index, withClip(track, trimmed));
};

const splitClip = (document: TimelineDocument, op: contract.SplitClipOp): TimelineDocument => {
  const newClipId = op.newClipId;
  if (isMissing(newClipId)) {
    throw missingId();
  }
  const [index, clip] = locateClip(document, op.clipId);
  const track = unlocked(trackAt(document, index));
  const leftMs = op.atMs - clip.startMs;
  const rightMs = clipEndMs(clip) - op.atMs;
  if (leftMs < MIN_CLIP_MS || rightMs < MIN_CLIP_MS) {
    throw new StudioOpError(
      "studio_split_out_of_range",
      "split inside the clip, away from its edges",
    );
  }
  const [leftFadeIn] = clampedFades(clip.fadeInMs, 0, leftMs);
  const [, rightFadeOut] = clampedFades(0, clip.fadeOutMs, rightMs);
  const left: Clip = { ...clip, durationMs: leftMs, fadeInMs: leftFadeIn, fadeOutMs: 0 };
  const right: Clip = {
    ...clip,
    id: newClipId,
    startMs: op.atMs,
    durationMs: rightMs,
    inMs: clip.inMs + sourceShift(clip, leftMs),
    fadeInMs: 0,
    fadeOutMs: rightFadeOut,
    transitionIn: null,
  };
  return replaced(
    document,
    index,
    withClips(track, [...track.clips.filter((item) => item.id !== clip.id), left, right]),
  );
};

const unique = (ids: readonly string[]): string[] => {
  if (new Set(ids).size !== ids.length) {
    throw new StudioOpError("studio_duplicate_id", "each clip may be listed once");
  }
  return [...ids];
};

const deleteClips = (document: TimelineDocument, op: contract.DeleteClipsOp): TimelineDocument => {
  let current = document;
  for (const clipId of unique(op.clipIds)) {
    const [index] = locateClip(current, clipId);
    const track = unlocked(trackAt(current, index));
    current = replaced(current, index, withoutClip(track, clipId));
  }
  return current;
};

const rippled = (track: Track, removed: readonly Clip[]): Track => {
  const removedIds = new Set(removed.map((clip) => clip.id));
  const kept = track.clips
    .filter((clip) => !removedIds.has(clip.id))
    .map((clip) => {
      const shift = removed
        .filter((item) => clipEndMs(item) <= clip.startMs)
        .reduce((total, item) => total + item.durationMs, 0);
      return shift === 0 ? clip : { ...clip, startMs: clip.startMs - shift };
    });
  return withClips(track, kept);
};

const rippleDelete = (
  document: TimelineDocument,
  op: contract.RippleDeleteOp,
): TimelineDocument => {
  const byTrack = new Map<number, Clip[]>();
  for (const clipId of unique(op.clipIds)) {
    const [index, clip] = locateClip(document, clipId);
    unlocked(trackAt(document, index));
    byTrack.set(index, [...(byTrack.get(index) ?? []), clip]);
  }
  let current = document;
  for (const [index, removed] of [...byTrack.entries()].sort(([left], [right]) => left - right)) {
    current = replaced(current, index, rippled(trackAt(current, index), removed));
  }
  return current;
};

const notApplicable = (message: string): StudioOpError =>
  new StudioOpError("studio_property_not_applicable", message);

const propertyChanges = (clip: Clip, op: contract.SetClipPropertiesOp): Partial<Clip> => {
  const changes: Partial<Clip> = {};
  if (!isMissing(op.speed)) {
    if (!TIMED_CLIP_KINDS.has(clip.kind)) {
      throw notApplicable("only video and audio clips have a speed");
    }
    changes.speed = op.speed;
  }
  if (!isMissing(op.volume)) {
    if (!SOUND_CLIP_KINDS.has(clip.kind)) {
      throw notApplicable("only video and audio clips have a volume");
    }
    changes.volume = op.volume;
  }
  if (!isMissing(op.transform)) {
    if (clip.kind === "audio") {
      throw notApplicable("audio clips have no transform");
    }
    changes.transform = normalizeTransform(op.transform);
  }
  if (!isMissing(op.filters)) {
    if (clip.kind !== "video" && clip.kind !== "image") {
      throw notApplicable("only video and image clips have filters");
    }
    changes.filters = normalizeFilters(op.filters);
  }
  if (!isMissing(op.text)) {
    if (!TEXT_CLIP_KINDS.has(clip.kind)) {
      throw notApplicable("only text and caption clips carry text");
    }
    changes.text = normalizeTextStyle(op.text);
  }
  if (!isMissing(op.fadeInMs)) {
    changes.fadeInMs = op.fadeInMs;
  }
  if (!isMissing(op.fadeOutMs)) {
    changes.fadeOutMs = op.fadeOutMs;
  }
  const fadeIn = op.fadeInMs ?? clip.fadeInMs;
  const fadeOut = op.fadeOutMs ?? clip.fadeOutMs;
  if (fadeIn + fadeOut > clip.durationMs) {
    throw new StudioOpError("studio_fade_too_long", "the fades are longer than the clip");
  }
  return changes;
};

const setClipProperties = (
  document: TimelineDocument,
  op: contract.SetClipPropertiesOp,
): TimelineDocument => {
  const [index, clip] = locateClip(document, op.clipId);
  const track = unlocked(trackAt(document, index));
  return replaced(document, index, withClip(track, { ...clip, ...propertyChanges(clip, op) }));
};

const setTransition = (
  document: TimelineDocument,
  op: contract.SetTransitionOp,
  assets: AssetCatalog,
): TimelineDocument => {
  const [index, clip] = locateClip(document, op.clipId);
  const track = unlocked(trackAt(document, index));
  const transition =
    op.transition !== null && op.transition.kind !== "cut"
      ? normalizeTransition(op.transition)
      : null;
  if (transition !== null) {
    const position = track.clips.findIndex((item) => item.id === clip.id);
    const problem = transitionProblem(track, position, transition, assets);
    if (problem !== null) {
      throw new StudioOpError(problem, `the transition into clip ${clip.id} is not possible`);
    }
  }
  return replaced(document, index, withClip(track, { ...clip, transitionIn: transition }));
};

const addTrack = (document: TimelineDocument, op: contract.AddTrackOp): TimelineDocument => {
  const id = op.track.id;
  if (isMissing(id)) {
    throw missingId();
  }
  if (document.tracks.length >= MAX_TRACKS) {
    throw new StudioOpError("studio_limit_exceeded", `a project has at most ${MAX_TRACKS} tracks`);
  }
  const track: Track = {
    id,
    kind: op.track.kind,
    name: op.track.name,
    muted: false,
    locked: false,
    hidden: false,
    clips: [],
  };
  const tracks = [...document.tracks];
  const position = isMissing(op.index) ? tracks.length : Math.min(op.index, tracks.length);
  tracks.splice(position, 0, track);
  return withTracks(document, tracks);
};

const updateTrack = (document: TimelineDocument, op: contract.UpdateTrackOp): TimelineDocument => {
  const index = locateTrack(document, op.trackId);
  const track = trackAt(document, index);
  return replaced(document, index, {
    ...track,
    name: op.name ?? track.name,
    muted: op.muted ?? track.muted,
    locked: op.locked ?? track.locked,
    hidden: op.hidden ?? track.hidden,
  });
};

const deleteTrack = (document: TimelineDocument, op: contract.DeleteTrackOp): TimelineDocument => {
  const index = locateTrack(document, op.trackId);
  unlocked(trackAt(document, index));
  return withTracks(
    document,
    document.tracks.filter((_, position) => position !== index),
  );
};

const reorderTracks = (
  document: TimelineDocument,
  op: contract.ReorderTracksOp,
): TimelineDocument => {
  const byId = new Map(document.tracks.map((track) => [track.id, track]));
  const requested = new Set(op.trackIds);
  const sameSet =
    requested.size === byId.size && [...requested].every((trackId) => byId.has(trackId));
  if (op.trackIds.length !== byId.size || !sameSet) {
    throw new StudioOpError("studio_invalid_track_order", "list every track exactly once");
  }
  return withTracks(
    document,
    op.trackIds.map((trackId) => trackAt(document, locateTrack(document, trackId))),
  );
};

const captionClip = (cue: contract.CaptionCue, style: contract.CaptionTrackStyle): Clip => {
  const id = cue.clipId;
  if (isMissing(id)) {
    throw missingId();
  }
  return normalizeClip({
    id,
    kind: "caption",
    startMs: cue.startMs,
    durationMs: cue.durationMs,
    text: {
      content: cue.content,
      font: style.font ?? "sans",
      size: style.size ?? 48,
      weight: style.weight ?? 600,
      color: style.color ?? "text",
      align: "center",
      background: style.background ?? "box",
    },
    transform: { x: 0.5, y: style.y ?? 0.85 },
  });
};

const addCaptions = (
  document: TimelineDocument,
  op: contract.AddCaptionsFromTranscriptOp,
): TimelineDocument => {
  const cues = op.cues;
  if (isMissing(cues)) {
    throw new StudioOpError("studio_transcript_unresolved", "the captions have not been resolved");
  }
  locateClip(document, op.sourceClipId);
  let current = document;
  let index: number;
  if (!isMissing(op.trackId)) {
    index = locateTrack(current, op.trackId);
    const track = unlocked(trackAt(current, index));
    if (track.kind !== "caption") {
      throw new StudioOpError("studio_track_kind_mismatch", "captions go on a caption track");
    }
  } else {
    if (isMissing(op.newTrackId)) {
      throw missingId();
    }
    current = addTrack(current, {
      op: "add_track",
      track: { id: op.newTrackId, kind: "caption", name: CAPTION_TRACK_NAME },
      index: 0,
    });
    index = 0;
  }
  const track = trackAt(current, index);
  const style = op.style ?? {};
  const clips = cues.map((cue) => captionClip(cue, style));
  return replaced(current, index, withClips(track, [...track.clips, ...clips]));
};

const setProject = (document: TimelineDocument, op: contract.SetProjectOp): TimelineDocument => {
  let current: TimelineDocument = { ...document };
  if (!isMissing(op.name)) {
    current = { ...current, name: op.name };
  }
  if (!isMissing(op.fps)) {
    current = { ...current, fps: op.fps };
  }
  if (!isMissing(op.aspect)) {
    const [width, height] = canvasSize(op.aspect);
    current = { ...current, aspect: op.aspect, width, height };
  }
  return current;
};

const putClip = (document: TimelineDocument, op: contract.PutClipOp): TimelineDocument => {
  const target = locateTrack(document, op.trackId);
  const clip = normalizeClip(op.clip);
  return withTracks(
    document,
    document.tracks.map((track, position) => {
      const without = withoutClip(track, clip.id);
      return position === target ? withClip(without, clip) : without;
    }),
  );
};

const dropClips = (document: TimelineDocument, op: contract.DropClipsOp): TimelineDocument => {
  const dropped = new Set(op.clipIds);
  return withTracks(
    document,
    document.tracks.map((track) =>
      withClips(
        track,
        track.clips.filter((clip) => !dropped.has(clip.id)),
      ),
    ),
  );
};

const putTrack = (document: TimelineDocument, op: contract.PutTrackOp): TimelineDocument => {
  const incoming: Track = {
    id: op.track.id,
    kind: op.track.kind,
    name: op.track.name,
    muted: op.track.muted ?? false,
    locked: op.track.locked ?? false,
    hidden: op.track.hidden ?? false,
    clips: (op.track.clips ?? []).map(normalizeClip),
  };
  const tracks = document.tracks.filter((track) => track.id !== incoming.id);
  tracks.splice(Math.min(op.index, tracks.length), 0, incoming);
  return withTracks(document, tracks);
};

const dropTrack = (document: TimelineDocument, op: contract.DropTrackOp): TimelineDocument =>
  withTracks(
    document,
    document.tracks.filter((track) => track.id !== op.trackId),
  );

export const applyOne = (
  document: TimelineDocument,
  op: StoredOp,
  assets: AssetCatalog,
): TimelineDocument => {
  switch (op.op) {
    case "add_clip":
      return addClip(document, op);
    case "move_clip":
      return moveClip(document, op);
    case "trim_clip":
      return trimClip(document, op);
    case "split_clip":
      return splitClip(document, op);
    case "delete_clips":
      return deleteClips(document, op);
    case "ripple_delete":
      return rippleDelete(document, op);
    case "set_clip_properties":
      return setClipProperties(document, op);
    case "set_transition":
      return setTransition(document, op, assets);
    case "add_track":
      return addTrack(document, op);
    case "update_track":
      return updateTrack(document, op);
    case "delete_track":
      return deleteTrack(document, op);
    case "reorder_tracks":
      return reorderTracks(document, op);
    case "add_captions_from_transcript":
      return addCaptions(document, op);
    case "set_project":
      return setProject(document, op);
    case "put_clip":
      return putClip(document, op);
    case "drop_clips":
      return dropClips(document, op);
    case "put_track":
      return putTrack(document, op);
    case "drop_track":
      return dropTrack(document, op);
  }
};

const settledTrack = (track: Track, assets: AssetCatalog): Track => ({
  ...track,
  clips: track.clips.map((clip, position) => {
    const transition = clip.transitionIn;
    if (transition === null) {
      return clip;
    }
    return transitionProblem(track, position, transition, assets) === null
      ? clip
      : { ...clip, transitionIn: null };
  }),
});

export const settled = (document: TimelineDocument, assets: AssetCatalog): TimelineDocument =>
  checkDocument(
    validatedDocument(
      withTracks(
        document,
        document.tracks.map((track) => settledTrack(track, assets)),
      ),
    ),
    assets,
  );

export const applyBatch = (
  document: TimelineDocument,
  ops: readonly StoredOp[],
  assets: AssetCatalog,
  { validateEach = true }: { validateEach?: boolean } = {},
): TimelineDocument => {
  let current = document;
  ops.forEach((op, index) => {
    try {
      current = applyOne(current, op, assets);
      if (validateEach) {
        current = settled(current, assets);
      }
    } catch (error) {
      if (error instanceof StudioOpError) {
        throw error.at(index);
      }
      throw error;
    }
  });
  return validateEach ? current : settled(current, assets);
};

export const sameValue = (left: unknown, right: unknown): boolean => {
  if (left === right) {
    return true;
  }
  if (Array.isArray(left) && Array.isArray(right)) {
    return (
      left.length === right.length && left.every((item, index) => sameValue(item, right[index]))
    );
  }
  if (
    typeof left === "object" &&
    typeof right === "object" &&
    left !== null &&
    right !== null &&
    !Array.isArray(left) &&
    !Array.isArray(right)
  ) {
    const leftEntries = Object.entries(left);
    const rightKeys = new Set(Object.keys(right));
    return (
      leftEntries.length === rightKeys.size &&
      leftEntries.every(
        ([key, value]) =>
          rightKeys.has(key) && sameValue(value, (right as Record<string, unknown>)[key]),
      )
    );
  }
  return false;
};

const clipIndex = (document: TimelineDocument): Map<string, [string, Clip]> =>
  new Map(
    document.tracks.flatMap((track) =>
      track.clips.map((clip): [string, [string, Clip]] => [clip.id, [track.id, clip]]),
    ),
  );

const trackProperties = (track: Track): [string, boolean, boolean, boolean] => [
  track.name,
  track.muted,
  track.locked,
  track.hidden,
];

const asContractTrack = (track: Track): contract.Track => ({ ...track, clips: [...track.clips] });

const trackOrderAfter = (document: TimelineDocument, ops: readonly StoredOp[]): string[] =>
  ops
    .reduce((current, op) => applyOne(current, op, new Map()), document)
    .tracks.map((track) => track.id);

export const inverseOps = (before: TimelineDocument, after: TimelineDocument): StoredOp[] => {
  const beforeTracks = new Map(
    before.tracks.map((track, index): [string, [number, Track]] => [track.id, [index, track]]),
  );
  const afterTracks = new Map(after.tracks.map((track) => [track.id, track]));
  const beforeClips = clipIndex(before);
  const afterClips = clipIndex(after);
  const ops: StoredOp[] = [];
  const dropped = [...afterClips.entries()]
    .filter(([clipId, [trackId]]) => {
      if (!beforeTracks.has(trackId)) {
        return false;
      }
      const previous = beforeClips.get(clipId);
      return previous === undefined || !afterTracks.has(previous[0]);
    })
    .map(([clipId]) => clipId)
    .sort();
  if (dropped.length > 0) {
    ops.push({ op: "drop_clips", clipIds: dropped });
  }
  for (const track of after.tracks) {
    if (!beforeTracks.has(track.id)) {
      ops.push({ op: "drop_track", trackId: track.id });
    }
  }
  for (const [trackId, [index, track]] of [...beforeTracks.entries()].sort(
    ([, [left]], [, [right]]) => left - right,
  )) {
    if (!afterTracks.has(trackId)) {
      ops.push({ op: "put_track", track: asContractTrack(track), index });
    }
  }
  for (const [trackId, [, track]] of beforeTracks) {
    const current = afterTracks.get(trackId);
    if (current !== undefined && !sameValue(trackProperties(current), trackProperties(track))) {
      ops.push({
        op: "update_track",
        trackId,
        name: track.name,
        muted: track.muted,
        locked: track.locked,
        hidden: track.hidden,
      });
    }
  }
  for (const [clipId, [trackId, clip]] of beforeClips) {
    if (!afterTracks.has(trackId)) {
      continue;
    }
    if (!sameValue(afterClips.get(clipId), [trackId, clip])) {
      ops.push({ op: "put_clip", trackId, clip });
    }
  }
  if (before.name !== after.name || before.aspect !== after.aspect || before.fps !== after.fps) {
    ops.push({ op: "set_project", name: before.name, aspect: before.aspect, fps: before.fps });
  }
  const order = before.tracks.map((track) => track.id);
  if (order.length > 0 && !sameValue(trackOrderAfter(after, ops), order)) {
    ops.push({ op: "reorder_tracks", trackIds: order });
  }
  return ops;
};
