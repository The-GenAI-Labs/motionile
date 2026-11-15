import { CheckIcon } from "lucide-react";
import type { ReactNode } from "react";

import { BrandMarkIcon } from "@/components/shared/brand-mark-icon";
import { galleryVideos } from "@/config/gallery";
import { ChapterHeading, Wide } from "@/features/marketing/components/chapter-heading";
import { platformList } from "@/features/publishing/platforms";

const rulerMarks = ["0:00", "0:10", "0:20", "0:30", "0:40"] as const;

const sceneClips = [
  { title: "Hook", width: "w-[18%]" },
  { title: "The idea", width: "w-[26%]" },
  { title: "Worked example", width: "w-[36%]" },
  { title: "Recap", width: "w-[20%]" },
] as const;

const waveform = [
  30, 55, 80, 45, 65, 90, 50, 70, 40, 85, 60, 35, 75, 55, 95, 45, 65, 30, 58, 82, 48, 72, 38, 66,
  44, 78, 52, 88, 36, 62, 74, 46, 84, 56, 68, 40, 92, 50, 64, 34, 76, 58, 86, 42, 70, 54, 80, 38,
] as const;

const renditions = [
  { aspect: "16:9", frame: "aspect-video h-full", poster: galleryVideos[0].poster },
  { aspect: "9:16", frame: "aspect-[9/16] h-full", poster: galleryVideos[7].poster },
  { aspect: "1:1", frame: "aspect-square h-full", poster: galleryVideos[2].poster },
] as const;

const clipClassName =
  "flex h-full items-center gap-2 overflow-hidden rounded-md border px-3 text-xs whitespace-nowrap";

function NarrationLane() {
  return (
    <div className="flex h-full items-center gap-[3px] rounded-md border border-cobalt-bright/50 bg-cobalt/40 px-3">
      {waveform.map((height, index) => (
        <span
          key={index}
          style={{ height: `${String(height)}%` }}
          className="min-w-px flex-1 rounded-full bg-foreground/80"
        />
      ))}
    </div>
  );
}

function StoryboardLane() {
  return (
    <div className="flex h-full gap-1">
      {sceneClips.map((clip) => (
        <span
          key={clip.title}
          className={`${clipClassName} ${clip.width} border-foreground/15 bg-elevated`}
        >
          <CheckIcon className="hidden size-3.5 shrink-0 text-brand sm:block" />
          <span className="truncate">{clip.title}</span>
        </span>
      ))}
    </div>
  );
}

function BrandLane() {
  return (
    <div className="flex h-full gap-1">
      <span
        className={`${clipClassName} w-[18%] border-brand/60 bg-brand text-brand-foreground sm:w-[9%]`}
      >
        <span className="truncate">Intro</span>
      </span>
      <span className={`${clipClassName} flex-1 border-dashed border-brand/50 text-brand`}>
        <BrandMarkIcon className="size-3.5" />
        <span className="truncate">Colours, fonts and watermark</span>
      </span>
      <span
        className={`${clipClassName} w-[18%] border-brand/60 bg-brand text-brand-foreground sm:w-[9%]`}
      >
        <span className="truncate">Outro</span>
      </span>
    </div>
  );
}

function AspectLane() {
  return (
    <div className="flex h-full items-center gap-3">
      {renditions.map((rendition) => (
        <span
          key={rendition.aspect}
          style={{ backgroundImage: `url(${rendition.poster})` }}
          className={`${rendition.frame} flex items-end overflow-hidden rounded-md border border-foreground/20 bg-cover bg-center p-1`}
        >
          <span className="rounded-sm bg-ink/80 px-1 font-mono text-[0.625rem]">
            {rendition.aspect}
          </span>
        </span>
      ))}
    </div>
  );
}

function PublishLane() {
  return (
    <div className="flex h-full items-center justify-end gap-1.5 overflow-hidden">
      <span className="h-px min-w-4 flex-1 bg-foreground/20" />
      {platformList.slice(0, 5).map((platform, index) => (
        <span
          key={platform.name}
          className={`${clipClassName} h-8 border-foreground/20 bg-ink ${index > 2 ? "hidden sm:flex" : ""}`}
        >
          {platform.name}
        </span>
      ))}
    </div>
  );
}

function AssistantLane() {
  return (
    <div className="flex h-full items-center gap-1.5">
      <span
        className={`${clipClassName} h-9 rounded-full border-foreground bg-foreground text-ink`}
      >
        Make a 30 second explainer on how HTTPS works
      </span>
      <span className="h-px min-w-4 flex-1 bg-foreground/20" />
    </div>
  );
}

interface Track {
  title: string;
  description: string;
  lane: ReactNode;
  height: string;
}

const tracks: readonly Track[] = [
  {
    title: "Narration comes first",
    description:
      "Every scene gets natural narration before anything is animated, so the visuals land on the exact word.",
    lane: <NarrationLane />,
    height: "h-16",
  },
  {
    title: "A storyboard you approve",
    description:
      "Read and edit every scene, see the credit cost, then approve. Nothing renders until you say so.",
    lane: <StoryboardLane />,
    height: "h-12",
  },
  {
    title: "Your brand on every frame",
    description: "Colours, fonts, logo, intro and outro come from your brand profile.",
    lane: <BrandLane />,
    height: "h-12",
  },
  {
    title: "Every aspect ratio",
    description:
      "One storyboard renders to 16:9 for YouTube, 9:16 for Shorts and Reels, and 1:1 for feeds.",
    lane: <AspectLane />,
    height: "h-20",
  },
  {
    title: "Publish everywhere",
    description:
      "Captions written for each platform, published through their official APIs or scheduled for later.",
    lane: <PublishLane />,
    height: "h-12",
  },
  {
    title: "Inside Claude and ChatGPT",
    description: "Create and publish from your assistant through the Motionile MCP server.",
    lane: <AssistantLane />,
    height: "h-12",
  },
];

export function FeatureTracks() {
  return (
    <section id="features" aria-labelledby="features-title" className="chapter-3 py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="features-title"
          label="Built for explaining"
          title={
            <>
              Enhance every scene with <Wide>perfectly layered</Wide> narration, music and motion
            </>
          }
          description="Everything a great explainer needs, from the first sentence of narration to the post on each channel."
        />
        <div className="relative mt-14 overflow-hidden rounded-2xl border border-foreground/15 bg-surface sm:mt-20">
          <div
            aria-hidden="true"
            className="hidden border-b border-foreground/15 bg-elevated/60 lg:grid lg:grid-cols-[22rem_minmax(0,1fr)]"
          >
            <p className="type-wide border-r border-foreground/15 px-6 py-3 text-xs text-muted-foreground">
              How waves interfere
            </p>
            <p className="flex justify-between px-6 py-3 font-mono text-xs text-muted-foreground">
              {rulerMarks.map((mark) => (
                <span key={mark}>{mark}</span>
              ))}
            </p>
          </div>
          <ul aria-label="Features">
            {tracks.map((track) => (
              <li
                key={track.title}
                className="grid border-b border-foreground/10 last:border-b-0 lg:grid-cols-[22rem_minmax(0,1fr)]"
              >
                <div className="flex flex-col gap-2 px-5 pt-6 pb-4 lg:border-r lg:border-foreground/15 lg:px-6 lg:py-7">
                  <h3 className="text-xl font-semibold tracking-tight">{track.title}</h3>
                  <p className="text-sm text-subtle-foreground">{track.description}</p>
                </div>
                <div
                  aria-hidden="true"
                  className="flex items-center overflow-hidden px-5 pb-6 lg:px-6 lg:py-7"
                >
                  <div className={`w-full ${track.height}`}>{track.lane}</div>
                </div>
              </li>
            ))}
          </ul>
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-6 left-[23.5rem] hidden lg:block"
          >
            <span className="playhead scrub-playhead absolute inset-y-0 w-px bg-brand shadow-[0_0_14px] shadow-brand">
              <span className="absolute top-0 left-1/2 h-2.5 w-3 -translate-x-1/2 rounded-b-sm bg-brand" />
            </span>
          </div>
        </div>
      </div>
    </section>
  );
}
