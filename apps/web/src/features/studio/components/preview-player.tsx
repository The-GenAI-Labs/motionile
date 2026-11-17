"use client";

import { Pause, Play, SkipBack, StepBack, StepForward } from "lucide-react";
import Image from "next/image";
import { type CSSProperties, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { useEditorSession } from "@/features/studio/hooks/use-editor-session";
import {
  type Clip,
  documentDurationMs,
  isMissing,
  TEXT_CLIP_KINDS,
  type Track,
} from "@/features/studio/lib/document";
import {
  activeClip,
  anchorTranslate,
  clipTransform,
  colorClasses,
  cssFilter,
  DRIFT_TOLERANCE_SECONDS,
  fadeFactor,
  fitStage,
  fontClasses,
  mediaSeconds,
  mediaVolume,
  soundTracks,
  type StageSize,
  textAlignClasses,
  textPixelSize,
  transitionFactor,
  visualLayers,
} from "@/features/studio/lib/preview";
import { formatTimecode } from "@/features/studio/lib/timecode";
import { frameMs, frameStep } from "@/features/studio/lib/timeline-math";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";
import type { StudioAsset } from "@/features/studio/types/studio.types";
import { cn } from "@/lib/utils/cn";

const MIN_PLAYBACK_RATE = 0.0625;
const MAX_PLAYBACK_RATE = 16;

interface ClockState {
  playheadMs: number;
  playing: boolean;
  rate: number;
}

const useClock = (durationMs: number): ClockState => {
  const playheadMs = useStudioEditorStore((state) => state.playheadMs);
  const playing = useStudioEditorStore((state) => state.playing);
  const shuttle = useStudioEditorStore((state) => state.shuttle);
  const rate = shuttle === 0 ? 1 : shuttle;

  useEffect(() => {
    if (!playing) {
      return undefined;
    }
    let frame = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const store = useStudioEditorStore.getState();
      const next = store.playheadMs + (now - last) * rate;
      last = now;
      if (next >= durationMs || next <= 0) {
        store.setPlayhead(Math.min(Math.max(next, 0), durationMs));
        store.setPlaying(false);
        return;
      }
      store.setPlayhead(next);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
    };
  }, [durationMs, playing, rate]);

  return { playheadMs, playing, rate };
};

const syncMedia = (
  element: HTMLMediaElement,
  clip: Clip | undefined,
  clock: ClockState,
  muted: boolean,
): void => {
  if (clip === undefined) {
    if (!element.paused) {
      element.pause();
    }
    return;
  }
  const target = mediaSeconds(clip, clock.playheadMs);
  element.muted = muted;
  element.volume = mediaVolume(clip, clock.playheadMs);
  const forward = clock.playing && clock.rate > 0;
  if (forward) {
    element.playbackRate = Math.min(
      MAX_PLAYBACK_RATE,
      Math.max(MIN_PLAYBACK_RATE, clock.rate * clip.speed),
    );
    if (Math.abs(element.currentTime - target) > DRIFT_TOLERANCE_SECONDS) {
      element.currentTime = target;
    }
    if (element.paused) {
      element.play().catch(() => undefined);
    }
    return;
  }
  if (!element.paused) {
    element.pause();
  }
  if (Math.abs(element.currentTime - target) > 0.02) {
    element.currentTime = target;
  }
};

function VisualLane({
  track,
  assets,
  stage,
  clock,
}: {
  track: Track;
  assets: readonly StudioAsset[];
  stage: StageSize;
  clock: ClockState;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const clip = activeClip(track, clock.playheadMs);
  const media = clip !== undefined && !TEXT_CLIP_KINDS.has(clip.kind) ? clip : undefined;
  const asset = media === undefined ? undefined : assets.find((item) => item.id === media.assetId);
  const source = media?.kind === "image" ? (asset?.posterUrl ?? asset?.proxyUrl) : asset?.proxyUrl;

  useEffect(() => {
    const element = videoRef.current;
    if (element !== null) {
      syncMedia(element, media?.kind === "video" ? media : undefined, clock, track.muted);
    }
  });

  if (clip === undefined) {
    return null;
  }
  const transform = clipTransform(clip);
  const opacity =
    transform.opacity *
    fadeFactor(clip, clock.playheadMs) *
    transitionFactor(clip, clock.playheadMs);

  if (TEXT_CLIP_KINDS.has(clip.kind) && clip.text !== null) {
    if (track.hidden) {
      return null;
    }
    const text = clip.text;
    const style: CSSProperties = {
      left: `${(transform.x * 100).toString()}%`,
      top: `${(transform.y * 100).toString()}%`,
      transform: `${anchorTranslate[text.align]} rotate(${transform.rotation.toString()}deg)`,
      fontSize: `${textPixelSize(text.size, stage, transform.scale).toString()}px`,
      fontWeight: text.weight,
      opacity: transform.opacity * fadeFactor(clip, clock.playheadMs),
    };
    return (
      <p
        className={cn(
          "absolute max-w-[90%] leading-tight whitespace-pre-wrap",
          colorClasses[text.color],
          fontClasses[text.font],
          textAlignClasses[text.align],
          text.background === "box" && "rounded bg-ink/60 px-[0.3em] py-[0.1em]",
          text.background === "outline" &&
            "[paint-order:stroke_fill] [-webkit-text-stroke:0.12em_var(--ink)]",
        )}
        style={style}
      >
        {text.content}
      </p>
    );
  }

  if (isMissing(source)) {
    return null;
  }
  const width = stage.width * transform.scale;
  const height = stage.height * transform.scale;
  const placement: CSSProperties = {
    width,
    height,
    left: transform.x * stage.width - width / 2,
    top: transform.y * stage.height - height / 2,
    opacity,
    transform: `rotate(${transform.rotation.toString()}deg)`,
    filter: cssFilter(clip),
  };
  if (clip.kind === "image") {
    return track.hidden ? null : (
      <div aria-hidden="true" className="absolute" style={placement}>
        <Image src={source} alt="" fill unoptimized sizes="100vw" className="object-contain" />
      </div>
    );
  }
  return (
    <video
      ref={videoRef}
      key={asset?.id}
      src={source}
      preload="auto"
      playsInline
      aria-hidden="true"
      tabIndex={-1}
      className={cn("absolute object-contain", track.hidden && "invisible")}
      style={placement}
    />
  );
}

function SoundLane({
  track,
  assets,
  clock,
}: {
  track: Track;
  assets: readonly StudioAsset[];
  clock: ClockState;
}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const clip = activeClip(track, clock.playheadMs);
  const asset = clip === undefined ? undefined : assets.find((item) => item.id === clip.assetId);

  useEffect(() => {
    const element = audioRef.current;
    if (element !== null) {
      syncMedia(element, clip, clock, track.muted);
    }
  });

  if (isMissing(asset?.proxyUrl)) {
    return null;
  }
  return (
    <audio ref={audioRef} key={asset.id} src={asset.proxyUrl} preload="auto" aria-hidden="true" />
  );
}

const useStageSize = () => {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<StageSize>({ width: 0, height: 0 });
  useEffect(() => {
    const element = ref.current;
    if (element === null) {
      return undefined;
    }
    const observer = new ResizeObserver((entries) => {
      const box = entries[0]?.contentRect;
      if (box !== undefined) {
        setSize({ width: box.width, height: box.height });
      }
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);
  return { ref, size };
};

export function PreviewPlayer() {
  const session = useEditorSession();
  const document = session.document;
  const durationMs = documentDurationMs(document);
  const clock = useClock(durationMs);
  const setPlaying = useStudioEditorStore((state) => state.setPlaying);
  const setPlayhead = useStudioEditorStore((state) => state.setPlayhead);
  const { ref, size } = useStageSize();
  const stage = fitStage(size, document);
  const timecode = formatTimecode(clock.playheadMs, document.fps);

  return (
    <section
      aria-labelledby="preview-heading"
      className="flex min-h-0 min-w-0 flex-col bg-background"
    >
      <h2 id="preview-heading" className="sr-only">
        Preview
      </h2>
      <div
        ref={ref}
        className="relative grid min-h-0 flex-1 place-items-center overflow-hidden p-3"
      >
        <figure
          aria-label={`Preview frame at ${timecode}`}
          className="relative overflow-hidden bg-ink shadow-lg"
          style={{ width: stage.width, height: stage.height }}
        >
          {durationMs === 0 ? (
            <figcaption className="absolute inset-0 grid place-items-center p-4 text-center text-sm text-paper">
              Add media to the timeline to see a preview.
            </figcaption>
          ) : null}
          {visualLayers(document).map((track) => (
            <VisualLane
              key={track.id}
              track={track}
              assets={session.assets}
              stage={stage}
              clock={clock}
            />
          ))}
          {soundTracks(document).map((track) => (
            <SoundLane key={track.id} track={track} assets={session.assets} clock={clock} />
          ))}
        </figure>
      </div>
      <div className="flex shrink-0 items-center justify-center gap-1 border-t px-2 py-1.5">
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => {
            setPlayhead(0);
          }}
        >
          <SkipBack aria-hidden="true" />
          <span className="sr-only">Go to the start</span>
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => {
            setPlayhead(frameStep(clock.playheadMs, document.fps, -1));
          }}
        >
          <StepBack aria-hidden="true" />
          <span className="sr-only">Previous frame</span>
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-keyshortcuts="Space"
          disabled={durationMs === 0}
          onClick={() => {
            if (!clock.playing && clock.playheadMs >= durationMs - frameMs(document.fps)) {
              setPlayhead(0);
            }
            setPlaying(!clock.playing);
          }}
        >
          {clock.playing ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
          <span className="sr-only">{clock.playing ? "Pause" : "Play"}</span>
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => {
            setPlayhead(Math.min(durationMs, frameStep(clock.playheadMs, document.fps, 1)));
          }}
        >
          <StepForward aria-hidden="true" />
          <span className="sr-only">Next frame</span>
        </Button>
        <p className="ml-2 font-mono text-xs tabular-nums">
          <span className="sr-only">Playhead </span>
          {timecode}
          <span className="text-muted-foreground">{` / ${formatTimecode(durationMs, document.fps)}`}</span>
        </p>
        {clock.playing && clock.rate !== 1 ? (
          <p className="ml-2 font-mono text-xs text-muted-foreground">{`${clock.rate.toString()}×`}</p>
        ) : null}
      </div>
    </section>
  );
}
