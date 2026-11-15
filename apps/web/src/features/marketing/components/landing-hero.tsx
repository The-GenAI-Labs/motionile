import { ArrowRightIcon, CheckIcon, MicIcon, PlayIcon, SparklesIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";
import { siteConfig } from "@/config/site";
import { Mark } from "@/features/marketing/components/chapter-heading";
import { EditorMock } from "@/features/marketing/components/editor-mock";

const highlights = ["Narrated", "Animated", "16:9, 9:16 and 1:1", "Publish everywhere"] as const;

const narrationBars = [40, 72, 52, 88, 60, 34, 78, 48, 66, 92, 56, 38, 70, 50] as const;

const floatingCardClassName =
  "scroll-drift absolute z-10 hidden rounded-2xl border border-foreground/10 bg-surface p-4 text-left shadow-2xl shadow-foreground/15 xl:flex";

export function LandingHero() {
  return (
    <section
      id="intro"
      aria-labelledby="hero-title"
      className="chapter-1 -mt-16 overflow-hidden pt-16"
    >
      <div className="mx-auto flex w-full max-w-7xl flex-col items-center px-4 pt-14 text-center sm:px-6 sm:pt-20">
        <Link
          href="/integrations/mcp"
          className="flex items-center gap-2 rounded-full border border-foreground/15 bg-surface py-1.5 pr-4 pl-2 text-sm transition-colors hover:border-foreground/40 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
        >
          <span className="flex items-center gap-1.5 rounded-full bg-tint-lime px-2.5 py-0.5 text-xs font-medium">
            <SparklesIcon aria-hidden="true" className="size-3" />
            New
          </span>
          Works inside Claude and ChatGPT
          <ArrowRightIcon aria-hidden="true" className="size-3.5" />
        </Link>
        <h1
          id="hero-title"
          className="type-display mt-8 text-[clamp(3.25rem,10.5vw,9.5rem)] text-balance"
        >
          The video editor you just <Mark>talk to</Mark>
        </h1>
        <p className="mt-8 max-w-2xl text-lg text-pretty text-subtle-foreground sm:text-xl">
          {siteConfig.name} is an AI video editor that runs in your browser. Describe a video and it
          writes the storyboard, records the narration, animates every scene and renders it. Then
          change anything with a sentence. Think Cursor, for video.
        </p>
        <div className="mt-9 flex flex-wrap justify-center gap-3">
          <Link
            href={publicAuthLinks.getStarted.href}
            prefetch={false}
            className={buttonVariants({ size: "pill-lg" })}
          >
            Start creating
            <ArrowRightIcon aria-hidden="true" />
          </Link>
          <Link href="/explore" className={buttonVariants({ variant: "outline", size: "pill-lg" })}>
            <PlayIcon aria-hidden="true" />
            Explore the gallery
          </Link>
        </div>
        <ul
          aria-label="Every video is"
          className="mt-8 flex flex-wrap justify-center gap-x-7 gap-y-2 text-sm text-subtle-foreground"
        >
          {highlights.map((highlight) => (
            <li key={highlight} className="flex items-center gap-2">
              <CheckIcon aria-hidden="true" className="size-4 text-foreground" />
              {highlight}
            </li>
          ))}
        </ul>
      </div>
      <div className="relative mx-auto mt-14 w-full max-w-[80rem] px-3 pb-20 sm:mt-20 sm:px-6 sm:pb-28">
        <div
          aria-hidden="true"
          className={`${floatingCardClassName} -top-12 -left-3 w-60 -rotate-3 flex-col gap-3 [--drift-from:4rem] [--drift-to:-6rem] 2xl:-left-12`}
        >
          <p className="flex items-center gap-2 text-sm font-medium">
            <span className="grid size-7 place-items-center rounded-full bg-tint-lilac">
              <MicIcon className="size-3.5" />
            </span>
            Narration ready
          </p>
          <div className="flex h-10 items-center justify-between">
            {narrationBars.map((height, index) => (
              <span
                key={index}
                style={{ height: `${String(height)}%` }}
                className="w-1 rounded-full bg-foreground"
              />
            ))}
          </div>
          <p className="text-xs text-muted-foreground">Voice: Aria, warm. 46 seconds.</p>
        </div>
        <div
          aria-hidden="true"
          className={`${floatingCardClassName} -right-3 bottom-32 w-60 rotate-2 flex-col gap-2.5 [--drift-from:7rem] [--drift-to:-3rem] 2xl:-right-12`}
        >
          <p className="text-sm font-medium">Published</p>
          {["YouTube", "TikTok", "LinkedIn"].map((channel) => (
            <p
              key={channel}
              className="flex items-center justify-between rounded-lg bg-background px-3 py-2 text-sm"
            >
              {channel}
              <span className="grid size-5 place-items-center rounded-full bg-tint-lime">
                <CheckIcon className="size-3" strokeWidth={3} />
              </span>
            </p>
          ))}
        </div>
        <div className="scroll-tilt">
          <EditorMock />
        </div>
      </div>
    </section>
  );
}
