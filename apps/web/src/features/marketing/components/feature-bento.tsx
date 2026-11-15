import { CheckIcon } from "lucide-react";
import type { ReactNode } from "react";

import { galleryVideos } from "@/config/gallery";
import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";
import { platformList } from "@/features/publishing/platforms";

const waveform = [
  30, 55, 80, 45, 65, 90, 50, 70, 40, 85, 60, 35, 75, 55, 95, 45, 65, 30, 58, 82, 48, 72, 38, 66,
  44, 78, 52, 88, 36, 62, 74, 46,
] as const;

const storyboardScenes = [
  { title: "Hook", seconds: "0:06" },
  { title: "The idea", seconds: "0:14" },
  { title: "Worked example", seconds: "0:18" },
] as const;

const swatches = ["bg-foreground", "bg-hot", "bg-clip-violet", "bg-surface"] as const;

const renditions = [
  { aspect: "16:9", frame: "aspect-video h-16 sm:h-24", poster: galleryVideos[0].poster },
  { aspect: "9:16", frame: "aspect-[9/16] h-24 sm:h-32", poster: galleryVideos[7].poster },
  { aspect: "1:1", frame: "aspect-square h-16 sm:h-24", poster: galleryVideos[2].poster },
] as const;

function NarrationArt() {
  return (
    <div className="flex h-24 items-center justify-between">
      {waveform.map((height, index) => (
        <span
          key={index}
          style={{ height: `${String(height)}%` }}
          className="w-1.5 rounded-full bg-foreground"
        />
      ))}
    </div>
  );
}

function StoryboardArt() {
  return (
    <div className="flex flex-col gap-2">
      {storyboardScenes.map((scene) => (
        <p
          key={scene.title}
          className="flex items-center justify-between rounded-xl bg-background px-4 py-3 text-sm"
        >
          <span className="flex items-center gap-2.5">
            <span className="grid size-5 place-items-center rounded-full bg-tint-lime">
              <CheckIcon className="size-3" strokeWidth={3} />
            </span>
            {scene.title}
          </span>
          <span className="font-mono text-xs text-muted-foreground">{scene.seconds}</span>
        </p>
      ))}
    </div>
  );
}

function BrandArt() {
  return (
    <div className="flex items-end justify-between">
      <p className="type-display text-8xl">Aa</p>
      <div className="flex">
        {swatches.map((swatch) => (
          <span
            key={swatch}
            className={`-ml-3 size-12 rounded-full border-2 border-tint-sun first:ml-0 ${swatch}`}
          />
        ))}
      </div>
    </div>
  );
}

function AspectArt() {
  return (
    <div className="flex items-end gap-3">
      {renditions.map((rendition) => (
        <span
          key={rendition.aspect}
          style={{ backgroundImage: `url(${rendition.poster})` }}
          className={`${rendition.frame} theme-night flex items-end overflow-hidden rounded-xl bg-cover bg-center p-1.5`}
        >
          <span className="rounded-md bg-ink/80 px-1.5 py-0.5 font-mono text-[0.625rem] text-foreground">
            {rendition.aspect}
          </span>
        </span>
      ))}
    </div>
  );
}

function PublishArt() {
  return (
    <div className="flex flex-wrap gap-2">
      {platformList.slice(0, 7).map((platform) => (
        <span
          key={platform.name}
          className="rounded-full bg-surface px-3.5 py-1.5 text-sm font-medium"
        >
          {platform.name}
        </span>
      ))}
    </div>
  );
}

function AssistantArt() {
  return (
    <div className="flex flex-col gap-2.5 text-sm">
      <p className="ml-auto rounded-2xl rounded-br-md bg-foreground px-4 py-2.5 text-background">
        Make a 30 second explainer on how HTTPS works
      </p>
      <p className="mr-auto flex items-center gap-2.5 rounded-2xl rounded-bl-md bg-surface px-4 py-2.5">
        <span className="size-2 rounded-full bg-hot" />
        Motionile is drafting the storyboard
      </p>
    </div>
  );
}

interface Feature {
  title: string;
  description: string;
  art: ReactNode;
  tone: string;
  span: string;
}

const features: readonly Feature[] = [
  {
    title: "Narration comes first",
    description:
      "Every scene gets natural narration before anything is animated, so the visuals land on the exact word.",
    art: <NarrationArt />,
    tone: "bg-tint-lilac",
    span: "lg:col-span-3",
  },
  {
    title: "A storyboard you approve",
    description:
      "Read and edit every scene, see the credit cost, then approve. Nothing renders until you say so.",
    art: <StoryboardArt />,
    tone: "bg-surface border border-foreground/10",
    span: "lg:col-span-3",
  },
  {
    title: "Your brand on every frame",
    description: "Colours, fonts, logo, intro and outro come from your brand profile.",
    art: <BrandArt />,
    tone: "bg-tint-sun",
    span: "lg:col-span-2",
  },
  {
    title: "Every aspect ratio",
    description:
      "One storyboard renders to 16:9 for YouTube, 9:16 for Shorts and Reels, and 1:1 for feeds.",
    art: <AspectArt />,
    tone: "bg-tint-sky",
    span: "lg:col-span-2",
  },
  {
    title: "Publish everywhere",
    description:
      "Captions written for each platform, published through their official APIs or scheduled for later.",
    art: <PublishArt />,
    tone: "bg-tint-peach",
    span: "lg:col-span-2",
  },
  {
    title: "Inside Claude and ChatGPT",
    description: "Create and publish from your assistant through the Motionile MCP server.",
    art: <AssistantArt />,
    tone: "bg-tint-lime",
    span: "lg:col-span-6",
  },
];

export function FeatureBento() {
  return (
    <section id="features" aria-labelledby="features-title" className="chapter-3 py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="features-title"
          label="Built for explaining"
          title={
            <>
              Enhance every scene with{" "}
              <Mark tone="[--mark:var(--tint-lilac)]">perfectly layered</Mark> narration, music and
              motion
            </>
          }
          description="Everything a great explainer needs, from the first sentence of narration to the post on each channel."
        />
        <ul
          aria-label="Features"
          className="mt-14 grid grid-cols-1 gap-4 sm:mt-20 sm:gap-5 lg:grid-cols-6"
        >
          {features.map((feature) => (
            <li
              key={feature.title}
              className={`scroll-drift flex min-w-0 flex-col justify-between gap-10 rounded-3xl p-7 [--drift-from:2.5rem] [--drift-to:-1rem] sm:p-9 ${feature.tone} ${feature.span} ${feature.span === "lg:col-span-6" ? "lg:flex-row lg:items-center" : ""}`}
            >
              <div className="flex max-w-md flex-col gap-3">
                <h3 className="type-display text-3xl tracking-[-0.035em] sm:text-4xl">
                  {feature.title}
                </h3>
                <p className="text-foreground/75">{feature.description}</p>
              </div>
              <div aria-hidden="true" className="lg:min-w-80">
                {feature.art}
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
