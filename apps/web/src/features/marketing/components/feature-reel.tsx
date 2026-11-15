import { CheckIcon } from "lucide-react";
import type { ReactNode } from "react";

import { galleryVideos } from "@/config/gallery";
import { LandingHeading, Serif } from "@/features/marketing/components/landing-heading";
import { platformList } from "@/features/publishing/platforms";

type Tone = "surface" | "cobalt" | "ember";

const toneClassNames: Record<Tone, string> = {
  surface: "border border-foreground/10 bg-surface text-foreground",
  cobalt: "panel-cobalt grain text-foreground",
  ember: "panel-ember grain text-brand-foreground",
};

const toneDescriptionClassNames: Record<Tone, string> = {
  surface: "text-subtle-foreground",
  cobalt: "text-foreground/85",
  ember: "text-brand-foreground/80",
};

const waveform = [
  30, 55, 80, 45, 65, 90, 50, 70, 40, 85, 60, 35, 75, 55, 95, 45, 65, 30, 58, 82, 48, 72, 38, 66,
] as const;

const storyboardScenes = ["Hook", "The idea", "Worked example"] as const;

const brandSwatches = ["bg-brand-foreground", "bg-cobalt", "bg-foreground", "bg-cobalt-bright"];

const aspectFrames = [
  { label: "16:9", className: "aspect-video w-40", poster: galleryVideos[0].poster },
  { label: "9:16", className: "aspect-[9/16] w-[4.5rem]", poster: galleryVideos[7].poster },
  { label: "1:1", className: "aspect-square w-24", poster: galleryVideos[2].poster },
] as const;

function NarrationVisual() {
  return (
    <div aria-hidden="true" className="relative flex h-20 items-center justify-between gap-1">
      {waveform.map((height, index) => (
        <span
          key={index}
          style={{ height: `${String(height)}%` }}
          className="w-1.5 rounded-full bg-foreground/80"
        />
      ))}
      <span className="playhead absolute inset-y-0 w-0.5 rounded-full bg-brand" />
    </div>
  );
}

function StoryboardVisual() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-2">
      {storyboardScenes.map((scene, index) => (
        <p
          key={scene}
          className="flex items-center justify-between rounded-xl border border-foreground/10 bg-ink/60 px-3.5 py-2.5 text-sm"
        >
          <span className="flex items-center gap-3">
            <span className="font-mono text-xs text-muted-foreground">{index + 1}</span>
            {scene}
          </span>
          <CheckIcon className="size-4 text-brand" />
        </p>
      ))}
    </div>
  );
}

function BrandVisual() {
  return (
    <div aria-hidden="true" className="flex items-end justify-between gap-4">
      <p className="font-display text-8xl leading-[0.8] italic">Aa</p>
      <div className="flex">
        {brandSwatches.map((swatch) => (
          <span
            key={swatch}
            className={`-ml-3 size-14 rounded-full border-2 border-brand first:ml-0 ${swatch}`}
          />
        ))}
      </div>
    </div>
  );
}

function AspectVisual() {
  return (
    <div aria-hidden="true" className="flex items-end gap-3">
      {aspectFrames.map((frame) => (
        <span
          key={frame.label}
          style={{ backgroundImage: `url(${frame.poster})` }}
          className={`${frame.className} flex items-end overflow-hidden rounded-xl border border-foreground/15 bg-cover bg-center p-1.5`}
        >
          <span className="rounded-full bg-ink/75 px-2 py-0.5 font-mono text-[0.625rem] backdrop-blur">
            {frame.label}
          </span>
        </span>
      ))}
    </div>
  );
}

function ChannelsVisual() {
  return (
    <div aria-hidden="true" className="flex flex-wrap gap-2">
      {platformList.slice(0, 8).map((platform) => (
        <span
          key={platform.name}
          className="rounded-full border border-foreground/25 bg-ink/45 px-3.5 py-1.5 text-sm backdrop-blur"
        >
          {platform.name}
        </span>
      ))}
    </div>
  );
}

function AssistantVisual() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-2.5 text-sm">
      <p className="ml-auto max-w-[85%] rounded-2xl rounded-br-md bg-foreground px-4 py-2.5 text-background">
        Make a 30 second explainer on how HTTPS works
      </p>
      <p className="mr-auto flex items-center gap-2.5 rounded-2xl rounded-bl-md border border-foreground/10 bg-ink/60 px-4 py-2.5">
        <span className="size-2 rounded-full bg-brand" />
        Motionile is drafting the storyboard
      </p>
    </div>
  );
}

interface Feature {
  title: string;
  description: string;
  tone: Tone;
  visual: ReactNode;
}

const features: readonly Feature[] = [
  {
    title: "Narration comes first",
    description:
      "Every scene gets natural narration before anything is animated, so the visuals land on the exact word.",
    tone: "cobalt",
    visual: <NarrationVisual />,
  },
  {
    title: "A storyboard you approve",
    description:
      "Read and edit every scene, see the credit cost, then approve. Nothing renders until you say so.",
    tone: "surface",
    visual: <StoryboardVisual />,
  },
  {
    title: "Your brand on every frame",
    description: "Colours, fonts, logo, intro and outro come from your brand profile.",
    tone: "ember",
    visual: <BrandVisual />,
  },
  {
    title: "Every aspect ratio",
    description:
      "One storyboard renders to 16:9 for YouTube, 9:16 for Shorts and Reels, and 1:1 for feeds.",
    tone: "surface",
    visual: <AspectVisual />,
  },
  {
    title: "Publish everywhere",
    description:
      "Captions written for each platform, published through their official APIs or scheduled for later.",
    tone: "cobalt",
    visual: <ChannelsVisual />,
  },
  {
    title: "Inside Claude and ChatGPT",
    description: "Create and publish from your assistant through the Motionile MCP server.",
    tone: "surface",
    visual: <AssistantVisual />,
  },
];

export function FeatureReel() {
  return (
    <section
      aria-labelledby="features-title"
      className="pin-scroll relative py-20 sm:py-28 pinned:py-0"
    >
      <div className="pin-stage pinned:pt-[4.5rem]">
        <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
          <LandingHeading
            id="features-title"
            label="Built for explaining"
            title={
              <>
                Enhance every scene with <Serif>perfectly layered</Serif> narration, music and
                motion
              </>
            }
            description="Everything a great explainer needs, from the first sentence of narration to the post on each channel."
          />
        </div>
        <ul
          aria-label="Features"
          tabIndex={0}
          className="pin-track mt-10 flex snap-x snap-mandatory gap-4 overflow-x-auto px-4 pb-4 [scrollbar-width:none] focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset sm:gap-5 sm:px-6 pinned:mt-8 lg:mt-12 lg:px-[max(1.5rem,calc((100vw-80rem)/2+1.5rem))] pinned:px-[max(1.5rem,calc((100cqw-80rem)/2+1.5rem))] [&::-webkit-scrollbar]:hidden"
        >
          {features.map((feature) => (
            <li
              key={feature.title}
              className={`flex h-[25rem] w-[min(84vw,24rem)] shrink-0 snap-center flex-col justify-between overflow-hidden rounded-[2rem] p-7 sm:w-[26rem] sm:p-8 pinned:h-[min(27rem,calc(100dvh-24rem))] ${toneClassNames[feature.tone]}`}
            >
              <div className="flex flex-col gap-4">
                <h3 className="text-[1.75rem] leading-[1.05] font-medium tracking-[-0.035em]">
                  {feature.title}
                </h3>
                <p className={toneDescriptionClassNames[feature.tone]}>{feature.description}</p>
              </div>
              {feature.visual}
            </li>
          ))}
        </ul>
        <div aria-hidden="true" className="mx-auto mt-8 hidden w-full max-w-7xl px-6 pinned:block">
          <div className="h-px w-full bg-foreground/15">
            <div className="pin-progress h-full bg-brand" />
          </div>
        </div>
      </div>
    </section>
  );
}
