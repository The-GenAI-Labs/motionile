"use client";

import { AudioLines, Blend, Type } from "lucide-react";
import { type CSSProperties, type KeyboardEvent, type PointerEvent, useRef } from "react";

import { useEditorSession } from "@/features/studio/hooks/use-editor-session";
import {
  type Clip,
  clipEndMs,
  isMissing,
  MIN_CLIP_MS,
  TIMED_CLIP_KINDS,
  type Track,
} from "@/features/studio/lib/document";
import { clipLabel, moveEdit, nudgeEdit, trimEdit } from "@/features/studio/lib/edits";
import { spokenDuration } from "@/features/studio/lib/timecode";
import {
  LARGE_NUDGE_MS,
  msToPx,
  NUDGE_MS,
  pxToMs,
  snapPoints,
  snapSpan,
  snapThresholdMs,
  snapTo,
} from "@/features/studio/lib/timeline-math";
import {
  type DragKind,
  type DragState,
  useStudioEditorStore,
} from "@/features/studio/store/studio-editor.store";
import type { StudioAsset } from "@/features/studio/types/studio.types";
import { cn } from "@/lib/utils/cn";

const DRAG_START_PX = 3;

const kindStyles = {
  video: "border-clip-violet",
  image: "border-clip-violet",
  audio: "border-clip-teal",
  text: "border-clip-amber",
  caption: "border-clip-pink",
} as const satisfies Record<Clip["kind"], string>;

const kindLabels = {
  video: "video clip",
  image: "image clip",
  audio: "audio clip",
  text: "title",
  caption: "caption",
} as const satisfies Record<Clip["kind"], string>;

interface DragOrigin {
  kind: DragKind;
  x: number;
  pointerId: number;
  moved: boolean;
  extend: boolean;
}

export interface TimelineClipProps {
  clip: Clip;
  track: Track;
  assets: readonly StudioAsset[];
  pxPerSecond: number;
}

const thumbnailStyle = (
  clip: Clip,
  asset: StudioAsset | undefined,
  pxPerSecond: number,
): CSSProperties | undefined => {
  if (
    isMissing(asset?.thumbnailsUrl) ||
    asset.durationMs === null ||
    asset.durationMs === 0 ||
    clip.kind !== "video"
  ) {
    return undefined;
  }
  const stripWidth = msToPx(asset.durationMs / clip.speed, pxPerSecond);
  const offset = msToPx(clip.inMs / clip.speed, pxPerSecond);
  return {
    backgroundImage: `url("${asset.thumbnailsUrl}")`,
    backgroundSize: `${stripWidth.toString()}px 100%`,
    backgroundPosition: `${(-offset).toString()}px 0`,
    backgroundRepeat: "no-repeat",
  };
};

const sourceLimitEndMs = (clip: Clip, asset: StudioAsset | undefined): number => {
  if (!TIMED_CLIP_KINDS.has(clip.kind) || isMissing(asset?.durationMs)) {
    return Number.POSITIVE_INFINITY;
  }
  return clip.startMs + (asset.durationMs - clip.inMs) / clip.speed;
};

const sourceLimitStartMs = (clip: Clip): number =>
  TIMED_CLIP_KINDS.has(clip.kind) ? clip.startMs - clip.inMs / clip.speed : 0;

export function TimelineClip({ clip, track, assets, pxPerSecond }: TimelineClipProps) {
  const session = useEditorSession();
  const selected = useStudioEditorStore((state) => state.selection.clipIds.includes(clip.id));
  const drag = useStudioEditorStore((state) =>
    state.drag?.clipId === clip.id ? state.drag : null,
  );
  const origin = useRef<DragOrigin | null>(null);
  const asset = assets.find((item) => item.id === clip.assetId);
  const label = clipLabel(clip, assets);

  const previewFor = (
    kind: DragKind,
    deltaMs: number,
    clientX: number,
    clientY: number,
  ): DragState => {
    const store = useStudioEditorStore.getState();
    const points = store.snapping
      ? snapPoints(session.document, {
          playheadMs: store.playheadMs,
          excludeClipIds: new Set([clip.id]),
        })
      : [];
    const threshold = snapThresholdMs(pxPerSecond);
    if (kind === "move") {
      const lane = window.document
        .elementFromPoint(clientX, clientY)
        ?.closest<HTMLElement>("[data-track-id]");
      const start = snapSpan(clip.startMs + deltaMs, clip.durationMs, points, threshold);
      return {
        kind,
        clipId: clip.id,
        previewStartMs: start,
        previewEndMs: start + clip.durationMs,
        previewTrackId: lane?.dataset["trackId"] ?? track.id,
      };
    }
    if (kind === "trim-start") {
      const candidate = snapTo(clip.startMs + deltaMs, points, threshold);
      const start = Math.min(
        clipEndMs(clip) - MIN_CLIP_MS,
        Math.max(0, sourceLimitStartMs(clip), candidate),
      );
      return {
        kind,
        clipId: clip.id,
        previewStartMs: Math.round(start),
        previewEndMs: clipEndMs(clip),
        previewTrackId: track.id,
      };
    }
    const candidate = snapTo(clipEndMs(clip) + deltaMs, points, threshold);
    const end = Math.max(
      clip.startMs + MIN_CLIP_MS,
      Math.min(sourceLimitEndMs(clip, asset), candidate),
    );
    return {
      kind,
      clipId: clip.id,
      previewStartMs: clip.startMs,
      previewEndMs: Math.floor(end),
      previewTrackId: track.id,
    };
  };

  const begin = (kind: DragKind, event: PointerEvent<HTMLElement>) => {
    if (event.button !== 0 || track.locked) {
      return;
    }
    event.stopPropagation();
    const target =
      event.currentTarget.closest<HTMLElement>("[data-clip-id]") ?? event.currentTarget;
    target.setPointerCapture(event.pointerId);
    origin.current = {
      kind,
      x: event.clientX,
      pointerId: event.pointerId,
      moved: false,
      extend: event.shiftKey || event.metaKey || event.ctrlKey,
    };
  };

  const onPointerMove = (event: PointerEvent<HTMLButtonElement>) => {
    const current = origin.current;
    if (current?.pointerId !== event.pointerId) {
      return;
    }
    const deltaPx = event.clientX - current.x;
    if (!current.moved && Math.abs(deltaPx) < DRAG_START_PX) {
      return;
    }
    current.moved = true;
    useStudioEditorStore
      .getState()
      .setDrag(
        previewFor(current.kind, pxToMs(deltaPx, pxPerSecond), event.clientX, event.clientY),
      );
  };

  const finish = (event: PointerEvent<HTMLButtonElement>) => {
    const current = origin.current;
    if (current?.pointerId !== event.pointerId) {
      return;
    }
    origin.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    const store = useStudioEditorStore.getState();
    const preview = store.drag;
    store.setDrag(null);
    if (!current.moved || preview === null) {
      store.selectClip(clip.id, current.extend);
      return;
    }
    if (preview.kind === "move") {
      const trackId = preview.previewTrackId === track.id ? null : preview.previewTrackId;
      if (preview.previewStartMs !== clip.startMs || trackId !== null) {
        const edit = moveEdit(clip, preview.previewStartMs, trackId);
        session.edit(edit.ops, edit.summary);
      }
      return;
    }
    const edit =
      preview.kind === "trim-start"
        ? trimEdit(clip, "start", preview.previewStartMs)
        : trimEdit(clip, "end", preview.previewEndMs);
    session.edit(edit.ops, edit.summary);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const store = useStudioEditorStore.getState();
    if (event.key === "Enter" && !event.altKey && !event.metaKey && !event.ctrlKey) {
      event.preventDefault();
      event.stopPropagation();
      store.selectClip(clip.id, event.shiftKey);
      return;
    }
    if (
      (event.key === "ArrowLeft" || event.key === "ArrowRight") &&
      !event.altKey &&
      !event.metaKey &&
      !event.ctrlKey
    ) {
      event.preventDefault();
      event.stopPropagation();
      const step = event.shiftKey ? LARGE_NUDGE_MS : NUDGE_MS;
      const targets = store.selection.clipIds.includes(clip.id)
        ? store.selection.clipIds
        : [clip.id];
      const edit = nudgeEdit(session.document, targets, event.key === "ArrowLeft" ? -step : step);
      if (edit !== null) {
        session.edit(edit.ops, edit.summary);
      }
      return;
    }
    if (event.key === "[" || event.key === "]") {
      event.preventDefault();
      event.stopPropagation();
      const edit = trimEdit(clip, event.key === "[" ? "start" : "end", store.playheadMs);
      session.edit(edit.ops, edit.summary);
    }
  };

  const startMs = drag?.previewStartMs ?? clip.startMs;
  const endMs = drag?.previewEndMs ?? clipEndMs(clip);
  const movedAway = drag?.kind === "move" && drag.previewTrackId !== track.id;
  const Icon = clip.kind === "audio" ? AudioLines : clip.text === null ? null : Type;

  return (
    <button
      type="button"
      data-clip-id={clip.id}
      aria-pressed={selected}
      aria-label={`${label}, ${kindLabels[clip.kind]} on ${track.name}, from ${spokenDuration(clip.startMs)} to ${spokenDuration(clipEndMs(clip))}`}
      aria-describedby="timeline-clip-help"
      className={cn(
        "absolute top-1 bottom-1 flex touch-none items-center overflow-hidden rounded-sm border-l-4 bg-elevated text-left text-xs text-foreground outline-none select-none focus-visible:ring-[3px] focus-visible:ring-ring",
        kindStyles[clip.kind],
        selected && "ring-2 ring-primary",
        drag !== null && "z-10 shadow-lg",
        movedAway && "opacity-40",
        track.locked ? "cursor-not-allowed" : "cursor-grab",
      )}
      style={{
        left: msToPx(startMs, pxPerSecond),
        width: Math.max(4, msToPx(endMs - startMs, pxPerSecond)),
      }}
      onPointerDown={(event) => {
        begin("move", event);
      }}
      onPointerMove={onPointerMove}
      onPointerUp={finish}
      onPointerCancel={() => {
        origin.current = null;
        useStudioEditorStore.getState().setDrag(null);
      }}
      onKeyDown={onKeyDown}
      onClick={(event) => {
        if (event.detail === 0) {
          useStudioEditorStore.getState().selectClip(clip.id, event.shiftKey);
        }
      }}
    >
      <span
        aria-hidden="true"
        className="absolute inset-0 opacity-60"
        style={thumbnailStyle(clip, asset, pxPerSecond)}
      />
      <span
        aria-hidden="true"
        className="absolute inset-y-0 left-0 z-10 w-2 cursor-ew-resize hover:bg-foreground/20"
        onPointerDown={(event) => {
          begin("trim-start", event);
        }}
      />
      <span className="relative flex min-w-0 items-center gap-1 rounded-sm bg-background/80 px-1 py-0.5">
        {clip.transitionIn === null ? null : (
          <Blend aria-hidden="true" className="size-3 shrink-0 text-subtle-foreground" />
        )}
        {Icon === null ? null : <Icon aria-hidden="true" className="size-3 shrink-0" />}
        <span className="truncate">{label}</span>
      </span>
      <span
        aria-hidden="true"
        className="absolute inset-y-0 right-0 z-10 w-2 cursor-ew-resize hover:bg-foreground/20"
        onPointerDown={(event) => {
          begin("trim-end", event);
        }}
      />
    </button>
  );
}
