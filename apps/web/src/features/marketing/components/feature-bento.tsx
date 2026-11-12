import {
  BotIcon,
  LayoutTemplateIcon,
  type LucideIcon,
  MicIcon,
  PaletteIcon,
  RectangleHorizontalIcon,
  SendIcon,
} from "lucide-react";

import { Accent, SectionHeading } from "@/features/marketing/components/section-heading";

interface Feature {
  title: string;
  description: string;
  icon: LucideIcon;
  span: string;
}

const features: readonly Feature[] = [
  {
    title: "Narration comes first",
    description:
      "Every scene gets natural narration before anything is animated, so the visuals land on the exact word.",
    icon: MicIcon,
    span: "lg:col-span-2",
  },
  {
    title: "A storyboard you approve",
    description:
      "Read and edit every scene, see the credit cost, then approve. Nothing renders until you say so.",
    icon: LayoutTemplateIcon,
    span: "",
  },
  {
    title: "Your brand on every frame",
    description: "Colours, fonts, logo, intro and outro come from your brand profile.",
    icon: PaletteIcon,
    span: "",
  },
  {
    title: "Every aspect ratio",
    description:
      "One storyboard renders to 16:9 for YouTube, 9:16 for Shorts and Reels, and 1:1 for feeds.",
    icon: RectangleHorizontalIcon,
    span: "lg:col-span-2",
  },
  {
    title: "Publish everywhere",
    description:
      "Captions written for each platform, published through their official APIs or scheduled for later.",
    icon: SendIcon,
    span: "lg:col-span-2",
  },
  {
    title: "Inside Claude and ChatGPT",
    description: "Create and publish from your assistant through the Motionile MCP server.",
    icon: BotIcon,
    span: "",
  },
];

const aspectFrames = [
  { label: "16:9", className: "aspect-video w-24" },
  { label: "9:16", className: "aspect-[9/16] w-10" },
  { label: "1:1", className: "aspect-square w-16" },
] as const;

const waveform = [30, 55, 80, 45, 65, 90, 50, 70, 40, 85, 60, 35, 75, 55, 95, 45, 65, 30] as const;

export function FeatureBento() {
  return (
    <section aria-labelledby="features-title" className="relative py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <SectionHeading
          id="features-title"
          eyebrow="Built for explaining"
          title={
            <>
              Enhance every scene with <Accent>perfectly layered</Accent> narration, music and
              motion
            </>
          }
          description="Everything a great explainer needs, from the first sentence of narration to the post on each channel."
        />
        <ul aria-label="Features" className="mt-16 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {features.map((feature, index) => (
            <li
              key={feature.title}
              className={`scroll-reveal group relative overflow-hidden rounded-2xl border border-foreground/10 bg-surface/60 p-7 transition-colors hover:border-brand/40 ${feature.span}`}
            >
              <div
                aria-hidden="true"
                className="absolute -top-24 -right-24 size-56 rounded-full bg-brand/0 blur-3xl transition-colors duration-500 group-hover:bg-brand/20"
              />
              <span className="relative grid size-11 place-items-center rounded-xl border border-brand/30 bg-brand/10 text-brand">
                <feature.icon aria-hidden="true" className="size-5" />
              </span>
              <h3 className="relative mt-6 text-xl font-semibold tracking-tight">
                {feature.title}
              </h3>
              <p className="relative mt-2 max-w-md text-subtle-foreground">{feature.description}</p>
              {index === 0 ? (
                <div
                  aria-hidden="true"
                  className="relative mt-8 flex h-16 items-end justify-between gap-1"
                >
                  {waveform.map((height, barIndex) => (
                    <span
                      key={barIndex}
                      style={{ height: `${String(height)}%` }}
                      className="w-1.5 rounded-full bg-gradient-to-t from-brand/30 to-brand"
                    />
                  ))}
                </div>
              ) : null}
              {index === 3 ? (
                <div aria-hidden="true" className="relative mt-8 flex items-end gap-4">
                  {aspectFrames.map((frame) => (
                    <span
                      key={frame.label}
                      className={`${frame.className} grid place-items-center rounded-md border border-brand/40 bg-brand/10 font-mono text-[0.625rem] text-brand`}
                    >
                      {frame.label}
                    </span>
                  ))}
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
