"use client";

import { PauseIcon, PlayIcon, RotateCcwIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { formatClock } from "@/features/marketing/lib/storyboard-plan";

const SCENE_SECONDS = 6;

const scenes = [
  {
    id: "sound-waves",
    name: "Hook",
    narration: "Every sound you hear is air being pushed back and forth.",
  },
  {
    id: "wave-interference",
    name: "The idea",
    narration: "When two waves meet, their crests add up and their troughs cancel out.",
  },
  {
    id: "signals",
    name: "Worked example",
    narration: "A microphone measures that wave thousands of times every second.",
  },
  {
    id: "light-and-colour",
    name: "Recap",
    narration: "Light is a wave too, and the length of each wave is the colour you see.",
  },
] as const;

const clipTints = ["bg-clip-violet", "bg-clip-teal", "bg-clip-amber", "bg-clip-pink"] as const;

const prefersReducedMotion = (): boolean =>
  typeof window.matchMedia === "function" &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function StoryboardCut() {
  const [dropped, setDropped] = useState<readonly boolean[]>(() => scenes.map(() => false));
  const [current, setCurrent] = useState(0);
  const [playing, setPlaying] = useState(false);
  const frameRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const inViewRef = useRef(false);

  const kept = scenes.map((_, index) => index).filter((index) => dropped[index] !== true);
  const scene = scenes[current] ?? scenes[0];

  useEffect(() => {
    const frame = frameRef.current;
    if (frame === null || typeof IntersectionObserver === "undefined") {
      return;
    }
    const observer = new IntersectionObserver(
      ([entry]) => {
        inViewRef.current = (entry?.intersectionRatio ?? 0) > 0.4;
        if (!inViewRef.current) {
          setPlaying(false);
        } else if (!prefersReducedMotion()) {
          setPlaying(true);
        }
      },
      { threshold: [0, 0.4] },
    );
    observer.observe(frame);
    return () => {
      observer.disconnect();
    };
  }, []);

  useEffect(() => {
    const video = videoRef.current;
    if (video === null) {
      return;
    }
    if (playing) {
      video.play().catch(() => {
        setPlaying(false);
      });
    } else {
      video.pause();
    }
  }, [playing, current]);

  const advance = () => {
    const position = kept.indexOf(current);
    const next = kept[(position + 1) % kept.length] ?? kept[0] ?? 0;
    setCurrent(next);
  };

  const toggleScene = (index: number) => {
    const next = dropped.map((value, position) => (position === index ? !value : value));
    if (next.every(Boolean)) {
      return;
    }
    setDropped(next);
    if (next[current] === true) {
      setCurrent(next.findIndex((value) => !value));
    }
  };

  const restore = () => {
    setDropped(scenes.map(() => false));
  };
  const runtime = kept.length * SCENE_SECONDS;

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
      <div className="theme-night flex flex-col gap-4 rounded-3xl bg-background p-3 text-foreground sm:p-4">
        <div
          ref={frameRef}
          className="relative aspect-square overflow-hidden rounded-2xl bg-surface"
        >
          <video
            ref={videoRef}
            key={scene.id}
            muted
            playsInline
            preload="none"
            poster={`/images/gallery/${scene.id}.webp`}
            aria-hidden="true"
            tabIndex={-1}
            onEnded={advance}
            className="size-full object-cover"
          >
            <source src={`/videos/gallery/${scene.id}.mp4`} type="video/mp4" />
          </video>
          <p className="absolute inset-x-4 bottom-4 rounded-xl bg-background/80 px-4 py-3 text-center text-base font-medium text-balance backdrop-blur">
            {scene.narration}
          </p>
          <p className="absolute top-3 left-3 rounded-md bg-background/80 px-2 py-1 font-mono text-xs">
            Scene {current + 1} · {scene.name}
          </p>
        </div>
        <div className="flex items-center gap-3 px-1">
          <button
            type="button"
            onClick={() => {
              setPlaying((value) => !value);
            }}
            className="grid size-10 shrink-0 place-items-center rounded-full bg-foreground text-background focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
          >
            {playing ? (
              <PauseIcon aria-hidden="true" className="size-4" />
            ) : (
              <PlayIcon aria-hidden="true" className="size-4" />
            )}
            <span className="sr-only">{playing ? "Pause the cut" : "Play the cut"}</span>
          </button>
          <div
            aria-hidden="true"
            style={{
              gridTemplateColumns: scenes
                .map((_, index) => (dropped[index] === true ? "0fr" : "1fr"))
                .join(" "),
            }}
            className="grid h-10 flex-1 gap-1 transition-[grid-template-columns] duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
          >
            {scenes.map((item, index) => (
              <span
                key={item.id}
                className={`min-w-0 overflow-hidden rounded-md ${clipTints[index] ?? ""} ${
                  index === current ? "ring-2 ring-foreground" : "opacity-80"
                }`}
              />
            ))}
          </div>
          <span className="font-mono text-xs text-muted-foreground tabular-nums">
            {formatClock(runtime)}
          </span>
        </div>
      </div>
      <div className="flex flex-col rounded-3xl border border-foreground/15 bg-surface p-5 sm:p-7">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-base font-semibold">Narration</h3>
          <button
            type="button"
            onClick={restore}
            disabled={kept.length === scenes.length}
            className="inline-flex h-9 items-center gap-2 rounded-full border border-foreground/15 px-3.5 text-sm disabled:opacity-40 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
          >
            <RotateCcwIcon aria-hidden="true" className="size-3.5" />
            Restore all scenes
          </button>
        </div>
        <ol aria-label="Narration by scene" className="mt-4 flex flex-col gap-2">
          {scenes.map((item, index) => {
            const isDropped = dropped[index] === true;
            const isLast = !isDropped && kept.length === 1;
            return (
              <li key={item.id}>
                <button
                  type="button"
                  aria-pressed={isDropped}
                  disabled={isLast}
                  onClick={() => {
                    toggleScene(index);
                  }}
                  className="grid w-full grid-cols-[auto_minmax(0,1fr)] gap-3 rounded-2xl border border-foreground/10 px-4 py-3 text-left transition-colors hover:border-foreground/40 disabled:cursor-not-allowed focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none aria-pressed:bg-background"
                >
                  <span
                    aria-hidden="true"
                    className={`mt-1.5 size-2.5 rounded-full ${clipTints[index] ?? ""}`}
                  />
                  <span>
                    <span className="block font-mono text-xs text-muted-foreground">
                      Scene {index + 1} · {item.name}
                    </span>
                    <span
                      className={`block text-lg leading-snug ${isDropped ? "text-muted-foreground line-through" : ""}`}
                    >
                      {item.narration}
                    </span>
                    <span className="sr-only">
                      {isDropped ? " Dropped from the cut." : " In the cut."}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
        <p className="mt-auto pt-5 text-sm text-subtle-foreground">
          Runtime{" "}
          <span className="font-mono text-foreground tabular-nums">{formatClock(runtime)}</span>
          {kept.length < scenes.length
            ? ` · ${scenes.length - kept.length} of ${scenes.length} scenes dropped`
            : " · every scene in the cut"}
        </p>
      </div>
    </div>
  );
}
