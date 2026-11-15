import { ArrowRightIcon, PlayIcon } from "lucide-react";
import type { ReactNode } from "react";

import { galleryVideos } from "@/config/gallery";
import { ChapterHeading, Wide } from "@/features/marketing/components/chapter-heading";

const sampleQuestion = galleryVideos[0].topic;

const storyboardPanels = [
  "bg-foreground/25",
  "bg-foreground/10",
  "bg-foreground/15",
  "bg-foreground/10",
  "bg-foreground/25",
  "bg-foreground/15",
] as const;

const narrationBars = [
  42, 68, 34, 80, 56, 72, 46, 88, 60, 38, 76, 52, 84, 44, 66, 58, 74, 36, 62, 50, 78, 40, 70, 54,
] as const;

function TopicFrame() {
  return (
    <div className="flex size-full items-center p-4">
      <p className="flex w-full items-center gap-2 rounded-full border border-foreground/40 bg-ink/60 px-4 py-2.5 text-sm">
        <span className="truncate">{sampleQuestion}</span>
        <span className="auth-caret h-4 w-0.5 shrink-0 bg-brand" />
      </p>
    </div>
  );
}

function StoryboardFrame() {
  return (
    <div className="grid size-full grid-cols-3 grid-rows-2 gap-1.5 p-4">
      {storyboardPanels.map((panel, index) => (
        <span key={index} className={`rounded-sm border border-foreground/25 ${panel}`} />
      ))}
    </div>
  );
}

function NarrationFrame() {
  return (
    <div className="flex size-full items-center gap-1 px-5 py-8">
      {narrationBars.map((height, index) => (
        <span
          key={index}
          style={{ height: `${String(height)}%` }}
          className="flex-1 rounded-full bg-foreground"
        />
      ))}
    </div>
  );
}

function VideoFrame() {
  return (
    <div
      style={{ backgroundImage: `url(${galleryVideos[0].poster})` }}
      className="grid size-full place-items-center bg-cover bg-center"
    >
      <span className="grid size-12 place-items-center rounded-full bg-foreground text-ink">
        <PlayIcon className="size-5" />
      </span>
    </div>
  );
}

interface LandingStep {
  title: string;
  description: string;
  frame: ReactNode;
  drift: string;
}

export const landingSteps: readonly LandingStep[] = [
  {
    title: "Topic",
    description: "Pick a topic from the catalog or ask any question in your own words.",
    frame: <TopicFrame />,
    drift: "lg:[--drift-from:3rem] lg:[--drift-to:-3rem]",
  },
  {
    title: "Storyboard",
    description:
      "Motionile plans every scene. Review, edit and approve the storyboard before anything renders.",
    frame: <StoryboardFrame />,
    drift: "lg:[--drift-from:-3rem] lg:[--drift-to:3rem]",
  },
  {
    title: "Narration",
    description:
      "Each scene gets natural narration first, so the visuals are timed to the real audio.",
    frame: <NarrationFrame />,
    drift: "lg:[--drift-from:3rem] lg:[--drift-to:-3rem]",
  },
  {
    title: "Video",
    description:
      "Scenes become smooth animations, rendered to video in 16:9, 9:16 and 1:1, ready to publish.",
    frame: <VideoFrame />,
    drift: "lg:[--drift-from:-3rem] lg:[--drift-to:3rem]",
  },
];

export function HowItWorks() {
  return (
    <section
      id="how-it-works"
      aria-labelledby="how-it-works-title"
      className="chapter-4 panel-cobalt grain overflow-hidden py-20 [--leak-at:104%_-18%] sm:py-32"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="how-it-works-title"
          label="How it works"
          surface="cobalt"
          title={
            <>
              From a question to a <Wide>finished video</Wide>
            </>
          }
          description="Four steps, and you stay in control of every one."
        />
        <div aria-hidden="true" className="mt-14 h-px bg-foreground/20 sm:mt-20">
          <div className="scroll-grow-x h-full bg-foreground" />
        </div>
        <ol
          aria-label="Steps"
          className="mt-10 grid gap-x-6 gap-y-12 sm:grid-cols-2 lg:grid-cols-4"
        >
          {landingSteps.map((step, index) => (
            <li
              key={step.title}
              className={`scroll-drift flex flex-col gap-5 [--drift-from:0rem] [--drift-to:0rem] ${step.drift}`}
            >
              <div
                aria-hidden="true"
                className="relative aspect-video overflow-hidden rounded-lg border border-foreground/40 bg-cobalt-deep/70 shadow-2xl shadow-cobalt-deep"
              >
                {step.frame}
              </div>
              <div className="flex items-start gap-4">
                <p aria-hidden="true" className="type-poster text-6xl text-foreground/50">
                  {index + 1}
                </p>
                <div className="flex flex-col gap-2 pt-1">
                  <h3 className="type-wide flex items-center gap-2 text-xl">
                    {step.title}
                    {index < landingSteps.length - 1 ? (
                      <ArrowRightIcon
                        aria-hidden="true"
                        className="hidden size-4 text-foreground/60 lg:block"
                      />
                    ) : null}
                  </h3>
                  <p className="text-sm text-foreground/85">{step.description}</p>
                </div>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
