import Image from "next/image";

import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";
import { HoverVideo } from "@/features/marketing/components/hover-video";

type FeatureMedia =
  { kind: "video"; id: string } | { kind: "image"; src: string; width: number; height: number };

interface Feature {
  file: string;
  title: string;
  description: string;
  tint: string;
  media: FeatureMedia;
}

const features: readonly Feature[] = [
  {
    file: "A001_narration.wav",
    title: "Narration comes first",
    description:
      "Every scene gets natural narration before anything is animated, so the visuals land on the exact word.",
    tint: "bg-clip-violet",
    media: { kind: "video", id: "sound-waves" },
  },
  {
    file: "A002_storyboard.json",
    title: "A storyboard you approve",
    description:
      "Read and edit every scene, see the credit cost, then approve. Nothing renders until you say so.",
    tint: "bg-clip-teal",
    media: { kind: "video", id: "recursion" },
  },
  {
    file: "A003_brand.kit",
    title: "Your brand on every frame",
    description: "Colours, fonts, logo, intro and outro come from your brand profile.",
    tint: "bg-clip-amber",
    media: {
      kind: "image",
      src: "/images/formats/feature-highlight.webp",
      width: 480,
      height: 270,
    },
  },
  {
    file: "A004_aspects.mov",
    title: "Every aspect ratio",
    description:
      "One storyboard renders to 16:9 for YouTube, 9:16 for Shorts and Reels, and 1:1 for feeds.",
    tint: "bg-clip-pink",
    media: { kind: "video", id: "fractals" },
  },
  {
    file: "A005_publish.queue",
    title: "Publish everywhere",
    description:
      "Captions written for each platform, published through their official APIs or scheduled for later.",
    tint: "bg-clip-violet",
    media: {
      kind: "image",
      src: "/images/formats/announcement-launch.webp",
      width: 480,
      height: 270,
    },
  },
  {
    file: "A006_mcp.server",
    title: "Inside Claude and ChatGPT",
    description: "Create and publish from your assistant through the Motionile MCP server.",
    tint: "bg-clip-teal",
    media: { kind: "image", src: "/images/formats/product-demo.webp", width: 480, height: 270 },
  },
  {
    file: "A007_scene_media.jpg",
    title: "Images and stock inside scenes",
    description:
      "AI-generated images and licensed stock photos and clips can sit inside the animated scenes, with every credit kept.",
    tint: "bg-clip-amber",
    media: { kind: "image", src: "/images/hero/football-match.webp", width: 1013, height: 801 },
  },
  {
    file: "A008_credentials.c2pa",
    title: "Made with AI, and labelled",
    description:
      "Every video carries an AI-disclosure label and is signed with C2PA content credentials.",
    tint: "bg-clip-pink",
    media: { kind: "video", id: "rule-110" },
  },
];

function FeatureMediaView({ media }: { media: FeatureMedia }) {
  if (media.kind === "video") {
    return (
      <HoverVideo
        src={`/videos/gallery/${media.id}.mp4`}
        poster={`/images/gallery/${media.id}.webp`}
        className="theme-night size-full bg-background"
        videoClassName="size-full object-cover"
      />
    );
  }
  return (
    <Image
      src={media.src}
      alt=""
      width={media.width}
      height={media.height}
      sizes="(min-width: 1024px) 22rem, (min-width: 640px) 45vw, 100vw"
      className="size-full object-cover"
    />
  );
}

export function FeatureClips() {
  return (
    <section id="features" aria-labelledby="features-title" className="chapter-4 py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="features-title"
          label="Sequence 02 · 8 clips"
          title={
            <>
              Every tool in the edit bay. None of the <Mark>busywork</Mark>
            </>
          }
          description="Everything a great explainer needs, from the first sentence of narration to the post on each channel. Hover a clip to play it."
        />
        <ul
          aria-label="Features"
          className="mt-14 grid gap-4 sm:mt-20 sm:grid-cols-2 lg:grid-cols-4"
        >
          {features.map((feature) => (
            <li
              key={feature.title}
              className="flex flex-col overflow-hidden rounded-2xl border border-foreground/15 bg-surface"
            >
              <p
                className={`flex items-center justify-between gap-2 px-3 py-1.5 font-mono text-[0.6875rem] text-foreground ${feature.tint}`}
              >
                <span className="truncate">{feature.file}</span>
                <span aria-hidden="true">●</span>
              </p>
              <div className="aspect-video overflow-hidden">
                <FeatureMediaView media={feature.media} />
              </div>
              <div className="flex flex-col gap-2 p-5">
                <h3 className="text-lg font-semibold tracking-tight">{feature.title}</h3>
                <p className="text-sm text-subtle-foreground">{feature.description}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
