"use client";

import type { KeyboardEvent, PointerEvent } from "react";

import { formatRulerLabel, formatTimecode, spokenDuration } from "@/features/studio/lib/timecode";
import { frameStep, msToPx, pxToMs, rulerTicks } from "@/features/studio/lib/timeline-math";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";
import { cn } from "@/lib/utils/cn";

export const RULER_HEIGHT = 28;

interface TimelineRulerProps {
  pxPerSecond: number;
  contentWidth: number;
  visibleFromMs: number;
  visibleToMs: number;
  durationMs: number;
}

export function TimelineRuler({
  pxPerSecond,
  contentWidth,
  visibleFromMs,
  visibleToMs,
  durationMs,
}: TimelineRulerProps) {
  const setPlayhead = useStudioEditorStore((state) => state.setPlayhead);
  const ticks = rulerTicks(visibleFromMs, visibleToMs, pxPerSecond);

  const seekTo = (event: PointerEvent<HTMLDivElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    setPlayhead(Math.max(0, pxToMs(event.clientX - bounds.left, pxPerSecond)));
  };

  return (
    <div
      aria-hidden="true"
      className="relative shrink-0 cursor-pointer touch-none border-b bg-surface select-none"
      style={{ width: contentWidth, height: RULER_HEIGHT }}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        useStudioEditorStore.getState().setPlaying(false);
        seekTo(event);
      }}
      onPointerMove={(event) => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) {
          seekTo(event);
        }
      }}
      onPointerUp={(event) => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) {
          event.currentTarget.releasePointerCapture(event.pointerId);
        }
      }}
    >
      {ticks.map((tick) => (
        <span
          key={tick.ms}
          className={cn("absolute bottom-0 border-l border-border", tick.major ? "h-3/5" : "h-1/4")}
          style={{ left: msToPx(tick.ms, pxPerSecond) }}
        >
          {tick.major ? (
            <span className="absolute top-[-0.9rem] left-1 font-mono text-[10px] text-muted-foreground">
              {formatRulerLabel(tick.ms)}
            </span>
          ) : null}
        </span>
      ))}
      <span
        className="absolute inset-y-0 bg-foreground/5"
        style={{ left: msToPx(durationMs, pxPerSecond), right: 0 }}
      />
    </div>
  );
}

interface PlayheadProps {
  pxPerSecond: number;
  offsetPx: number;
  durationMs: number;
  fps: number;
}

export function Playhead({ pxPerSecond, offsetPx, durationMs, fps }: PlayheadProps) {
  const playheadMs = useStudioEditorStore((state) => state.playheadMs);
  const setPlayhead = useStudioEditorStore((state) => state.setPlayhead);
  const left = offsetPx + msToPx(playheadMs, pxPerSecond);

  const scrub = (event: PointerEvent<HTMLDivElement>) => {
    const content = event.currentTarget.closest<HTMLElement>("[data-timeline-content]");
    if (content === null) {
      return;
    }
    const bounds = content.getBoundingClientRect();
    setPlayhead(Math.max(0, pxToMs(event.clientX - bounds.left - offsetPx, pxPerSecond)));
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    let next: number | null = null;
    if (event.key === "ArrowLeft") {
      next = event.shiftKey ? playheadMs - 1_000 : frameStep(playheadMs, fps, -1);
    } else if (event.key === "ArrowRight") {
      next = event.shiftKey ? playheadMs + 1_000 : frameStep(playheadMs, fps, 1);
    } else if (event.key === "Home") {
      next = 0;
    } else if (event.key === "End") {
      next = durationMs;
    }
    if (next === null) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    setPlayhead(Math.min(Math.max(0, next), Math.max(durationMs, next)));
  };

  return (
    <div className="pointer-events-none absolute top-0 bottom-0 z-30 w-px bg-hot" style={{ left }}>
      <div
        role="slider"
        tabIndex={0}
        aria-label="Playhead"
        aria-valuemin={0}
        aria-valuemax={Math.max(durationMs, playheadMs)}
        aria-valuenow={Math.round(playheadMs)}
        aria-valuetext={`${spokenDuration(playheadMs)}, frame ${formatTimecode(playheadMs, fps)}`}
        className="pointer-events-auto absolute top-0 -left-1.5 h-3 w-3 touch-none cursor-ew-resize rounded-b-sm bg-hot outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
        onKeyDown={onKeyDown}
        onPointerDown={(event) => {
          event.currentTarget.setPointerCapture(event.pointerId);
          useStudioEditorStore.getState().setPlaying(false);
        }}
        onPointerMove={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) {
            scrub(event);
          }
        }}
        onPointerUp={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) {
            event.currentTarget.releasePointerCapture(event.pointerId);
          }
        }}
      />
    </div>
  );
}
