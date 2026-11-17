"use client";

import { Blend, Magnet, Plus, Scissors, Trash2, Type, ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Slider } from "@/components/ui/slider";
import { Playhead, RULER_HEIGHT, TimelineRuler } from "@/features/studio/components/timeline-ruler";
import { TRACK_HEADER_WIDTH, TrackRow } from "@/features/studio/components/timeline-track";
import { useEditorSession } from "@/features/studio/hooks/use-editor-session";
import { documentDurationMs, type TrackKind } from "@/features/studio/lib/document";
import {
  addTextEdit,
  addTrackOp,
  canHaveTransition,
  deleteEdit,
  type Edit,
  findClip,
  splitEdit,
  trackKindLabels,
  transitionEdit,
} from "@/features/studio/lib/edits";
import {
  msToPx,
  pxToMs,
  sliderToZoom,
  ZOOM_SLIDER_MAX,
  zoomAround,
  zoomedBy,
  zoomToSlider,
} from "@/features/studio/lib/timeline-math";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";

const TRAILING_MS = 10_000;
const OVERSCAN_PX = 400;
const TRACK_KINDS: readonly TrackKind[] = ["video", "overlay", "audio", "caption"];

interface Viewport {
  scrollLeft: number;
  width: number;
}

const useViewport = () => {
  const ref = useRef<HTMLDivElement>(null);
  const [viewport, setViewport] = useState<Viewport>({ scrollLeft: 0, width: 0 });
  useEffect(() => {
    const element = ref.current;
    if (element === null) {
      return undefined;
    }
    let frame = 0;
    const measure = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        setViewport({ scrollLeft: element.scrollLeft, width: element.clientWidth });
      });
    };
    measure();
    element.addEventListener("scroll", measure, { passive: true });
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => {
      cancelAnimationFrame(frame);
      element.removeEventListener("scroll", measure);
      observer.disconnect();
    };
  }, []);
  return { ref, viewport };
};

export function Timeline() {
  const session = useEditorSession();
  const document = session.document;
  const pxPerSecond = useStudioEditorStore((state) => state.pxPerSecond);
  const setZoom = useStudioEditorStore((state) => state.setZoom);
  const snapping = useStudioEditorStore((state) => state.snapping);
  const toggleSnapping = useStudioEditorStore((state) => state.toggleSnapping);
  const selection = useStudioEditorStore((state) => state.selection);
  const { ref, viewport } = useViewport();
  const durationMs = documentDurationMs(document);
  const contentWidth = Math.max(
    msToPx(durationMs + TRAILING_MS, pxPerSecond),
    viewport.width - TRACK_HEADER_WIDTH,
  );
  const visibleFromMs = pxToMs(Math.max(0, viewport.scrollLeft - OVERSCAN_PX), pxPerSecond);
  const visibleToMs = pxToMs(viewport.scrollLeft + viewport.width + OVERSCAN_PX, pxPerSecond);
  const selectedClip =
    selection.clipIds.length === 1 && selection.clipIds[0] !== undefined
      ? findClip(document, selection.clipIds[0])
      : null;

  useEffect(() => {
    const element = ref.current;
    if (element === null) {
      return undefined;
    }
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) {
        return;
      }
      event.preventDefault();
      const store = useStudioEditorStore.getState();
      const current = store.pxPerSecond;
      const next = zoomedBy(current, event.deltaY < 0 ? 1 : -1);
      const anchor = event.clientX - element.getBoundingClientRect().left - TRACK_HEADER_WIDTH;
      store.setZoom(next);
      element.scrollLeft = zoomAround(current, next, Math.max(0, anchor), element.scrollLeft);
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      element.removeEventListener("wheel", onWheel);
    };
  }, [ref]);

  useEffect(
    () =>
      useStudioEditorStore.subscribe((state, previous) => {
        const element = ref.current;
        if (element === null || !state.playing || state.playheadMs === previous.playheadMs) {
          return;
        }
        const x = msToPx(state.playheadMs, state.pxPerSecond);
        const visibleWidth = element.clientWidth - TRACK_HEADER_WIDTH;
        if (x < element.scrollLeft || x > element.scrollLeft + visibleWidth) {
          element.scrollLeft = Math.max(0, x - visibleWidth * 0.1);
        }
      }),
    [ref],
  );

  const apply = (edit: Edit | null) => {
    if (edit !== null) {
      session.edit(edit.ops, edit.summary);
    }
  };

  return (
    <section
      aria-labelledby="timeline-heading"
      className="flex h-full min-h-0 flex-col border-t bg-background"
    >
      <p id="timeline-clip-help" className="sr-only">
        Press Enter to select. Arrow keys nudge the clip. Open and close square brackets trim it to
        the playhead.
      </p>
      <div className="flex shrink-0 flex-wrap items-center gap-1 border-b bg-surface px-2 py-1">
        <h2 id="timeline-heading" className="mr-2 text-sm font-medium">
          Timeline
        </h2>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            apply(addTextEdit(document, useStudioEditorStore.getState().playheadMs));
          }}
        >
          <Type aria-hidden="true" />
          Title
        </Button>
        <Button
          variant="ghost"
          size="sm"
          aria-keyshortcuts="Control+K Meta+K"
          onClick={() => {
            apply(
              splitEdit(document, selection.clipIds, useStudioEditorStore.getState().playheadMs),
            );
          }}
        >
          <Scissors aria-hidden="true" />
          Split
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={selection.clipIds.length === 0}
          aria-keyshortcuts="Backspace Delete"
          onClick={() => {
            apply(deleteEdit(selection.clipIds, false));
          }}
        >
          <Trash2 aria-hidden="true" />
          Delete
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={selection.clipIds.length === 0}
          aria-keyshortcuts="Shift+Backspace"
          onClick={() => {
            apply(deleteEdit(selection.clipIds, true));
          }}
        >
          Ripple delete
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={
            selectedClip === null || !canHaveTransition(selectedClip.track, selectedClip.clip)
          }
          onClick={() => {
            if (selectedClip !== null) {
              apply(transitionEdit(selectedClip.clip, "crossfade"));
            }
          }}
        >
          <Blend aria-hidden="true" />
          Crossfade
        </Button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm">
              <Plus aria-hidden="true" />
              Track
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {TRACK_KINDS.map((kind) => (
              <DropdownMenuItem
                key={kind}
                onSelect={() => {
                  session.edit(
                    [addTrackOp(document, kind)],
                    `Added a ${trackKindLabels[kind].toLowerCase()} track`,
                  );
                }}
              >
                {`${trackKindLabels[kind]} track`}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
        <div className="ml-auto flex items-center gap-1">
          <Button
            variant="ghost"
            size="sm"
            aria-pressed={snapping}
            aria-keyshortcuts="S"
            onClick={toggleSnapping}
          >
            <Magnet aria-hidden="true" />
            Snap
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-keyshortcuts="-"
            onClick={() => {
              setZoom(zoomedBy(pxPerSecond, -1));
            }}
          >
            <ZoomOut aria-hidden="true" />
            <span className="sr-only">Zoom out</span>
          </Button>
          <Slider
            className="w-28"
            min={0}
            max={ZOOM_SLIDER_MAX}
            step={1}
            value={[zoomToSlider(pxPerSecond)]}
            thumbLabel="Timeline zoom"
            thumbValueText={`${Math.round(pxPerSecond).toString()} pixels per second`}
            onValueChange={(values) => {
              const value = values[0];
              if (value !== undefined) {
                setZoom(sliderToZoom(value));
              }
            }}
          />
          <Button
            variant="ghost"
            size="icon-sm"
            aria-keyshortcuts="="
            onClick={() => {
              setZoom(zoomedBy(pxPerSecond, 1));
            }}
          >
            <ZoomIn aria-hidden="true" />
            <span className="sr-only">Zoom in</span>
          </Button>
        </div>
      </div>
      <div ref={ref} className="relative min-h-0 flex-1 overflow-auto">
        <div
          data-timeline-content
          className="relative"
          style={{ width: TRACK_HEADER_WIDTH + contentWidth }}
        >
          <div className="sticky top-0 z-40 flex" style={{ height: RULER_HEIGHT }}>
            <div
              className="sticky left-0 z-10 shrink-0 border-r border-b bg-surface"
              style={{ width: TRACK_HEADER_WIDTH }}
            />
            <TimelineRuler
              pxPerSecond={pxPerSecond}
              contentWidth={contentWidth}
              visibleFromMs={visibleFromMs}
              visibleToMs={visibleToMs}
              durationMs={durationMs}
            />
          </div>
          {document.tracks.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">
              Add a track with the Track button, or drag media here.
            </p>
          ) : (
            <ul aria-label="Tracks">
              {document.tracks.map((track) => (
                <TrackRow
                  key={track.id}
                  track={track}
                  pxPerSecond={pxPerSecond}
                  contentWidth={contentWidth}
                  visibleFromMs={visibleFromMs}
                  visibleToMs={visibleToMs}
                />
              ))}
            </ul>
          )}
          <Playhead
            pxPerSecond={pxPerSecond}
            offsetPx={TRACK_HEADER_WIDTH}
            durationMs={durationMs}
            fps={document.fps}
          />
        </div>
      </div>
    </section>
  );
}
