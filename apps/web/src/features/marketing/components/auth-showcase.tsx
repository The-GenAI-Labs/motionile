import { ArrowUpIcon, ChevronDownIcon, PlusIcon, SparklesIcon } from "lucide-react";

import { galleryVideos } from "@/config/gallery";
import { HoverVideo } from "@/features/marketing/components/hover-video";

const showcaseCards = [
  { video: galleryVideos[6], height: "h-[58%]", delay: "[--rise-delay:0ms]" },
  { video: galleryVideos[1], height: "h-[76%]", delay: "[--rise-delay:120ms]" },
  { video: galleryVideos[0], height: "h-full", delay: "[--rise-delay:240ms]" },
  { video: galleryVideos[3], height: "h-[84%]", delay: "[--rise-delay:360ms]" },
  { video: galleryVideos[8], height: "h-[62%]", delay: "[--rise-delay:480ms]" },
] as const;

const floatDelays = [
  "[--float-delay:0ms]",
  "[--float-delay:700ms]",
  "[--float-delay:1400ms]",
  "[--float-delay:2100ms]",
  "[--float-delay:2800ms]",
] as const;

const suggestions = ["Explain a concept", "Make a launch video", "Add animated captions"] as const;

export function AuthShowcase() {
  return (
    <div
      aria-hidden="true"
      className="relative flex h-full flex-col items-center justify-center overflow-hidden rounded-[2rem] border border-foreground/10 bg-gradient-to-b from-surface/80 to-ink"
    >
      <div className="bg-column-lines absolute inset-0" />
      <div className="glow-pulse absolute -top-32 left-1/2 h-80 w-[36rem] -translate-x-1/2 rounded-full bg-brand/20 blur-[110px]" />
      <div className="glow-pulse absolute -bottom-40 left-1/2 h-96 w-[40rem] -translate-x-1/2 rounded-full bg-brand/35 blur-[120px]" />
      <div className="relative flex h-[min(26rem,46vh)] w-full items-end justify-center gap-3 px-8">
        {showcaseCards.map(({ video, height, delay }, index) => (
          <div
            key={video.id}
            className={`auth-card-rise flex w-1/5 max-w-40 flex-col gap-2 ${height} ${delay}`}
          >
            <p className="truncate font-mono text-[0.6875rem] text-muted-foreground">
              @motionile · {video.subject.toLowerCase()}
            </p>
            <HoverVideo
              src={video.video}
              poster={video.poster}
              playInView
              className={`auth-card-float relative flex-1 overflow-hidden rounded-2xl border border-foreground/10 bg-surface shadow-2xl shadow-ink ${floatDelays[index] ?? ""}`}
              videoClassName="size-full object-cover"
            >
              <div className="absolute inset-0 bg-gradient-to-t from-ink/70 via-transparent to-transparent" />
              <p className="absolute inset-x-3 bottom-3 text-xs font-medium text-balance">
                {video.title}
              </p>
            </HoverVideo>
          </div>
        ))}
      </div>
      <div className="relative -mt-12 flex w-[min(34rem,85%)] flex-col gap-4">
        <div className="rounded-2xl border border-foreground/15 bg-elevated/90 p-4 shadow-2xl shadow-ink backdrop-blur">
          <p className="flex min-h-12 items-start text-sm font-medium">
            <span className="auth-typing inline-block overflow-hidden align-bottom whitespace-nowrap">
              Explain how two waves interfere, in 45 seconds
            </span>
            <span className="auth-caret ml-0.5 inline-block h-5 w-0.5 bg-brand" />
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
              <span className="grid size-8 place-items-center rounded-full bg-brand text-brand-foreground">
                <ArrowUpIcon className="size-4" />
              </span>
            </div>
          </div>
        </div>
        <ul className="flex flex-wrap justify-center gap-2">
          {suggestions.map((suggestion) => (
            <li
              key={suggestion}
              className="rounded-full border border-foreground/10 bg-surface/70 px-3.5 py-1.5 text-xs text-subtle-foreground"
            >
              {suggestion}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
