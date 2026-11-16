import { ArrowUpIcon, ChevronDownIcon, PlusIcon, SparklesIcon } from "lucide-react";

import { galleryVideos } from "@/config/gallery";
import { HoverVideo } from "@/features/marketing/components/hover-video";

const fanCards = [
  {
    video: galleryVideos[6],
    place: "-rotate-[14deg] translate-y-10 z-0",
    size: "w-[clamp(6rem,8vw,8.5rem)]",
    delay: "[--rise-delay:0ms] [--float-delay:0ms]",
    tag: { label: "@physics", className: "-top-4 left-1 rotate-[14deg] bg-tint-sky" },
  },
  {
    video: galleryVideos[1],
    place: "-rotate-[7deg] translate-y-3 z-10",
    size: "w-[clamp(7rem,9.5vw,10rem)]",
    delay: "[--rise-delay:120ms] [--float-delay:700ms]",
    tag: null,
  },
  {
    video: galleryVideos[0],
    place: "z-20",
    size: "w-[clamp(9rem,13vw,13rem)]",
    delay: "[--rise-delay:240ms] [--float-delay:1400ms]",
    tag: null,
  },
  {
    video: galleryVideos[3],
    place: "rotate-[7deg] translate-y-3 z-10",
    size: "w-[clamp(7rem,9.5vw,10rem)]",
    delay: "[--rise-delay:360ms] [--float-delay:2100ms]",
    tag: null,
  },
  {
    video: galleryVideos[8],
    place: "rotate-[14deg] translate-y-10 z-0",
    size: "w-[clamp(6rem,8vw,8.5rem)]",
    delay: "[--rise-delay:480ms] [--float-delay:2800ms]",
    tag: { label: "@computing", className: "right-0 -bottom-4 -rotate-[14deg] bg-tint-lime" },
  },
] as const;

const suggestions = [
  { label: "Explain a concept", tone: "bg-tint-lime" },
  { label: "Make a launch video", tone: "bg-tint-lilac" },
  { label: "Add animated captions", tone: "bg-tint-sky" },
] as const;

export function AuthShowcase() {
  return (
    <div
      aria-hidden="true"
      className="relative flex h-full flex-col items-center justify-center gap-10 overflow-hidden rounded-[2rem] border border-foreground/10 bg-surface px-8 py-12"
    >
      <div className="absolute -top-40 left-1/2 h-80 w-[40rem] -translate-x-1/2 rounded-full bg-tint-lilac/50 blur-[120px]" />
      <div className="absolute -bottom-48 left-1/2 h-80 w-[40rem] -translate-x-1/2 rounded-full bg-tint-lime/40 blur-[120px]" />
      <div className="relative flex max-w-xl flex-col items-center text-center">
        <p className="type-display text-[clamp(2.5rem,3.8vw,3.75rem)] text-balance">
          Turn any question into a <span className="mark">finished video</span>
        </p>
        <p className="mt-4 max-w-md text-sm text-muted-foreground">
          Describe it in a sentence. Motionile writes the script, records the narration and animates
          every scene.
        </p>
      </div>
      <ul className="relative flex items-center justify-center">
        {fanCards.map(({ video, place, size, delay, tag }) => (
          <li key={video.id} className={`relative -mx-3 shrink-0 ${place} ${size}`}>
            <div className={`auth-card-rise ${delay}`}>
              <HoverVideo
                src={video.video}
                poster={video.poster}
                playInView
                className="theme-night auth-card-float relative aspect-[3/4] overflow-hidden rounded-2xl border-4 border-paper bg-elevated shadow-2xl shadow-foreground/20"
                videoClassName="size-full object-cover"
              >
                <div className="absolute inset-0 bg-gradient-to-t from-ink/75 via-transparent to-transparent" />
                <p className="absolute inset-x-3 bottom-3 text-xs font-medium text-balance text-foreground">
                  {video.title}
                </p>
              </HoverVideo>
            </div>
            {tag ? (
              <span
                className={`absolute z-30 rounded-full px-3 py-1 font-mono text-xs font-medium text-foreground shadow-lg shadow-foreground/10 ${tag.className}`}
              >
                {tag.label}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      <div className="relative mt-4 flex w-[min(34rem,100%)] flex-col gap-3">
        <div className="rounded-2xl border border-foreground/15 bg-surface p-4 shadow-xl shadow-foreground/10">
          <p className="flex min-h-12 items-start text-left text-sm font-medium">
            <span className="auth-typing inline-block overflow-hidden align-bottom whitespace-nowrap">
              Explain how two waves interfere, in 45 seconds
            </span>
            <span className="auth-caret ml-0.5 inline-block h-5 w-0.5 bg-foreground" />
          </p>
          <div className="mt-3 flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs">
              <span className="grid size-7 place-items-center rounded-full border border-foreground/15">
                <PlusIcon className="size-3.5" />
              </span>
              <span className="inline-flex items-center gap-1 font-medium">
                Auto
                <ChevronDownIcon className="size-3.5 text-muted-foreground" />
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="grid size-7 place-items-center rounded-full text-muted-foreground">
                <SparklesIcon className="size-3.5" />
              </span>
              <span className="grid size-8 place-items-center rounded-full bg-foreground text-background">
                <ArrowUpIcon className="size-4" />
              </span>
            </div>
          </div>
        </div>
        <ul className="flex flex-wrap justify-center gap-2">
          {suggestions.map(({ label, tone }) => (
            <li
              key={label}
              className={`rounded-full px-3.5 py-1.5 text-xs font-medium text-foreground ${tone}`}
            >
              {label}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
