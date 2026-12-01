"use client";

import { useState } from "react";

import { HoverVideo } from "@/features/marketing/components/hover-video";

const aspects = [
  {
    label: "16:9",
    use: "YouTube and the web",
    size: "1920×1080",
    clip: "[clip-path:inset(21.875%_0_round_1rem)]",
  },
  {
    label: "9:16",
    use: "Shorts, Reels and TikTok",
    size: "1080×1920",
    clip: "[clip-path:inset(0_21.875%_round_1rem)]",
  },
  {
    label: "1:1",
    use: "Feeds and LinkedIn",
    size: "1080×1080",
    clip: "[clip-path:inset(0_round_1rem)]",
  },
] as const;

export function AspectSwitch() {
  const [selected, setSelected] = useState(0);
  const aspect = aspects[selected] ?? aspects[0];

  return (
    <div className="flex flex-col gap-5 rounded-3xl border border-foreground/15 bg-surface p-5 sm:p-7">
      <div className="theme-night relative mx-auto aspect-square w-full max-w-md rounded-2xl bg-background">
        <div
          className={`size-full transition-[clip-path] duration-700 ease-[cubic-bezier(0.65,0,0.35,1)] motion-reduce:transition-none ${aspect.clip}`}
        >
          <HoverVideo
            src="/videos/gallery/spiral-galaxies.mp4"
            poster="/images/gallery/spiral-galaxies.webp"
            playInView
            className="size-full"
            videoClassName="size-full object-cover"
          />
        </div>
        <span
          aria-hidden="true"
          className="absolute top-3 left-3 rounded-md bg-surface/85 px-2 py-1 font-mono text-xs text-foreground"
        >
          {aspect.label} · {aspect.size}
        </span>
      </div>
      <div role="group" aria-label="Aspect ratio" className="flex flex-wrap justify-center gap-2">
        {aspects.map((item, index) => (
          <button
            key={item.label}
            type="button"
            aria-pressed={index === selected}
            onClick={() => {
              setSelected(index);
            }}
            className="rounded-full border border-foreground/15 px-4 py-2 font-mono text-sm transition-colors hover:border-foreground/40 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none aria-pressed:border-foreground aria-pressed:bg-tint-lime"
          >
            {item.label}
          </button>
        ))}
      </div>
      <p aria-live="polite" className="text-center text-sm text-subtle-foreground">
        {aspect.label} for {aspect.use}, rendered from the same storyboard.
      </p>
    </div>
  );
}
