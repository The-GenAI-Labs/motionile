import { CheckIcon, PlayIcon } from "lucide-react";
import type { ReactNode } from "react";

import { galleryVideos } from "@/config/gallery";
import { LandingHeading, Serif } from "@/features/marketing/components/landing-heading";

const sampleQuestion = galleryVideos[0].topic;

const narrationBars = [
  42, 68, 34, 80, 56, 72, 46, 88, 60, 38, 76, 52, 84, 44, 66, 58, 74, 36, 62, 50,
] as const;

const storyboardScenes = [
  { title: "Hook", seconds: "0:06" },
  { title: "The idea", seconds: "0:14" },
  { title: "Worked example", seconds: "0:18" },
] as const;

const renditions = ["16:9", "9:16", "1:1"] as const;

function TopicVisual() {
  return (
    <p className="flex items-center gap-3 rounded-2xl border border-foreground/15 bg-ink/60 px-4 py-4 text-sm sm:text-base">
      <span className="truncate">{sampleQuestion}</span>
      <span className="auth-caret h-5 w-0.5 shrink-0 bg-brand" />
    </p>
  );
}

function StoryboardVisual() {
  return (
    <div className="flex flex-col gap-2">
      {storyboardScenes.map((scene) => (
        <p
          key={scene.title}
          className="flex items-center justify-between rounded-xl border border-foreground/10 bg-ink/60 px-3.5 py-2.5 text-sm"
        >
          <span className="flex items-center gap-2.5">
            <CheckIcon className="size-4 text-brand" />
            {scene.title}
          </span>
          <span className="font-mono text-xs text-muted-foreground">{scene.seconds}</span>
        </p>
      ))}
    </div>
  );
}

function NarrationVisual() {
  return (
    <div className="flex h-28 items-center justify-between gap-1 rounded-2xl border border-foreground/10 bg-ink/60 px-5">
      {narrationBars.map((height, index) => (
        <span
          key={index}
          style={{ height: `${String(height)}%` }}
          className="w-1.5 rounded-full bg-gradient-to-t from-brand/40 to-brand"
        />
      ))}
    </div>
  );
}

function VideoVisual() {
  return (
    <div
      style={{ backgroundImage: `url(${galleryVideos[0].poster})` }}
      className="relative flex aspect-video items-end justify-between overflow-hidden rounded-2xl border border-foreground/20 bg-cover bg-center p-3"
    >
      <span className="grid size-10 place-items-center rounded-full bg-foreground text-background">
        <PlayIcon className="size-4" />
      </span>
      <span className="flex gap-1.5">
        {renditions.map((rendition) => (
          <span
            key={rendition}
            className="rounded-full bg-ink/75 px-2 py-0.5 font-mono text-[0.625rem] backdrop-blur"
          >
            {rendition}
          </span>
        ))}
      </span>
    </div>
  );
}

interface LandingStep {
  title: string;
  description: string;
  visual: ReactNode;
  surface: string;
  numeral: string;
  offset: string;
}

const plainSurface = "border border-foreground/10 bg-surface";

export const landingSteps: readonly LandingStep[] = [
  {
    title: "Topic",
    description: "Pick a topic from the catalog or ask any question in your own words.",
    visual: <TopicVisual />,
    surface: plainSurface,
    numeral: "text-brand",
    offset: "top-24",
  },
  {
    title: "Storyboard",
    description:
      "Motionile plans every scene. Review, edit and approve the storyboard before anything renders.",
    visual: <StoryboardVisual />,
    surface: plainSurface,
    numeral: "text-brand",
    offset: "top-28",
  },
  {
    title: "Narration",
    description:
      "Each scene gets natural narration first, so the visuals are timed to the real audio.",
    visual: <NarrationVisual />,
    surface: plainSurface,
    numeral: "text-brand",
    offset: "top-32",
  },
  {
    title: "Video",
    description:
      "Scenes become smooth animations, rendered to video in 16:9, 9:16 and 1:1, ready to publish.",
    visual: <VideoVisual />,
    surface: "panel-cobalt grain",
    numeral: "text-foreground",
    offset: "top-36",
  },
];

export function HowItWorks() {
  return (
    <section
      id="how-it-works"
      aria-labelledby="how-it-works-title"
      className="relative scroll-mt-20 py-20 sm:py-28"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <LandingHeading
          id="how-it-works-title"
          label="How it works"
          title={
            <>
              From a question to a <Serif>finished video</Serif>
            </>
          }
          description="Four steps, and you stay in control of every one."
        />
        <ol aria-label="Steps" className="mt-14 flex flex-col gap-5 sm:mt-20">
          {landingSteps.map((step, index) => (
            <li
              key={step.title}
              className={`grid items-center [@media(min-height:40rem)]:sticky gap-8 overflow-hidden rounded-[2rem] p-7 shadow-[0_-1.5rem_3rem_-1rem] shadow-ink sm:p-10 md:grid-cols-[auto_minmax(0,1fr)_minmax(0,22rem)] md:gap-12 lg:p-14 ${step.surface} ${step.offset}`}
            >
              <p
                aria-hidden="true"
                className={`font-display text-7xl leading-[0.8] italic sm:text-8xl md:w-24 ${step.numeral}`}
              >
                {index + 1}
              </p>
              <div className="flex flex-col gap-3">
                <h3 className="text-3xl font-medium tracking-[-0.035em] sm:text-5xl">
                  {step.title}
                </h3>
                <p className="max-w-md text-base text-foreground/75 sm:text-lg">
                  {step.description}
                </p>
              </div>
              <div aria-hidden="true">{step.visual}</div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
