"use client";

import { Eye, EyeOff, Lock, LockOpen, Trash2, Volume2, VolumeX } from "lucide-react";
import type { DragEvent } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { TimelineClip } from "@/features/studio/components/timeline-clip";
import { useEditorSession } from "@/features/studio/hooks/use-editor-session";
import type { Track } from "@/features/studio/lib/document";
import { addAssetEdit, trackKindLabels } from "@/features/studio/lib/edits";
import { msToPx, pxToMs, visibleClips } from "@/features/studio/lib/timeline-math";
import { ASSET_DRAG_TYPE } from "@/features/studio/schemas/studio.schema";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";
import { cn } from "@/lib/utils/cn";

export const TRACK_HEADER_WIDTH = 176;
export const TRACK_HEIGHT = 56;

interface TrackRowProps {
  track: Track;
  pxPerSecond: number;
  contentWidth: number;
  visibleFromMs: number;
  visibleToMs: number;
}

function TrackToggle({
  pressed,
  label,
  onToggle,
  on,
  off,
}: {
  pressed: boolean;
  label: string;
  onToggle: () => void;
  on: typeof Eye;
  off: typeof Eye;
}) {
  const Icon = pressed ? on : off;
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      className="size-7"
      aria-pressed={pressed}
      onClick={onToggle}
    >
      <Icon aria-hidden="true" className="size-3.5" />
      <span className="sr-only">{label}</span>
    </Button>
  );
}

export function TrackRow({
  track,
  pxPerSecond,
  contentWidth,
  visibleFromMs,
  visibleToMs,
}: TrackRowProps) {
  const session = useEditorSession();
  const selectedTrack = useStudioEditorStore((state) => state.selection.trackId === track.id);
  const selectTrack = useStudioEditorStore((state) => state.selectTrack);
  const ghost = useStudioEditorStore((state) =>
    state.drag?.kind === "move" && state.drag.previewTrackId === track.id ? state.drag : null,
  );
  const ghostIsForeign = ghost !== null && !track.clips.some((clip) => clip.id === ghost.clipId);

  const update = (
    change: { muted?: boolean; locked?: boolean; hidden?: boolean },
    summary: string,
  ) => {
    session.edit([{ op: "update_track", trackId: track.id, ...change }], summary);
  };

  const onDragOver = (event: DragEvent<HTMLDivElement>) => {
    if (event.dataTransfer.types.includes(ASSET_DRAG_TYPE)) {
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
    }
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    const assetId = event.dataTransfer.getData(ASSET_DRAG_TYPE);
    const asset = session.assets.find((item) => item.id === assetId);
    if (asset === undefined) {
      return;
    }
    event.preventDefault();
    const bounds = event.currentTarget.getBoundingClientRect();
    const atMs = pxToMs(event.clientX - bounds.left, pxPerSecond);
    const edit = addAssetEdit(session.document, asset, atMs, track.id);
    if (edit === null) {
      toast.error(
        track.locked
          ? "The track is locked. Unlock it before you add clips."
          : `${asset.label} cannot go on a ${trackKindLabels[track.kind].toLowerCase()} track.`,
      );
      return;
    }
    session.edit(edit.ops, edit.summary);
  };

  const clips = visibleClips(track.clips, visibleFromMs, visibleToMs);
  const visual = track.kind !== "audio";

  return (
    <li className="flex border-b" style={{ height: TRACK_HEIGHT }}>
      <div
        className={cn(
          "sticky left-0 z-20 flex shrink-0 items-center gap-1 border-r bg-surface px-2",
          selectedTrack && "bg-elevated",
        )}
        style={{ width: TRACK_HEADER_WIDTH }}
      >
        <button
          type="button"
          aria-pressed={selectedTrack}
          className="min-w-0 flex-1 truncate rounded-sm text-left text-xs font-medium outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
          onClick={() => {
            selectTrack(track.id);
          }}
        >
          {track.name}
          <span className="sr-only">{`, ${trackKindLabels[track.kind]} track, ${track.clips.length.toString()} clips`}</span>
        </button>
        <TrackToggle
          pressed={track.muted}
          label={`Mute ${track.name}`}
          on={VolumeX}
          off={Volume2}
          onToggle={() => {
            update({ muted: !track.muted }, track.muted ? "Unmuted a track" : "Muted a track");
          }}
        />
        <TrackToggle
          pressed={track.locked}
          label={`Lock ${track.name}`}
          on={Lock}
          off={LockOpen}
          onToggle={() => {
            update({ locked: !track.locked }, track.locked ? "Unlocked a track" : "Locked a track");
          }}
        />
        {visual ? (
          <TrackToggle
            pressed={track.hidden}
            label={`Hide ${track.name}`}
            on={EyeOff}
            off={Eye}
            onToggle={() => {
              update({ hidden: !track.hidden }, track.hidden ? "Showed a track" : "Hid a track");
            }}
          />
        ) : null}
        <Button
          variant="ghost"
          size="icon-sm"
          className="size-7"
          disabled={track.locked}
          onClick={() => {
            session.edit([{ op: "delete_track", trackId: track.id }], `Deleted ${track.name}`);
          }}
        >
          <Trash2 aria-hidden="true" className="size-3.5" />
          <span className="sr-only">{`Delete ${track.name}`}</span>
        </Button>
      </div>
      <div
        role="group"
        aria-label={`${track.name} clips`}
        data-track-id={track.id}
        className={cn(
          "relative shrink-0",
          track.locked && "bg-crosshatch",
          track.hidden && "opacity-60",
        )}
        style={{ width: contentWidth }}
        onDragOver={onDragOver}
        onDrop={onDrop}
      >
        {clips.map((clip) => (
          <TimelineClip
            key={clip.id}
            clip={clip}
            track={track}
            assets={session.assets}
            pxPerSecond={pxPerSecond}
          />
        ))}
        {ghost !== null && ghostIsForeign ? (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute top-1 bottom-1 rounded-sm border-2 border-dashed border-primary"
            style={{
              left: msToPx(ghost.previewStartMs, pxPerSecond),
              width: msToPx(ghost.previewEndMs - ghost.previewStartMs, pxPerSecond),
            }}
          />
        ) : null}
      </div>
    </li>
  );
}
