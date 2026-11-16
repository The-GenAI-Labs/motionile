import { ArrowRightIcon, CheckIcon, SparklesIcon } from "lucide-react";
import Link from "next/link";

import { Mark } from "@/features/marketing/components/chapter-heading";
import { EditorMock } from "@/features/marketing/components/editor-mock";

const highlights = ["Narrated", "Animated", "16:9, 9:16 and 1:1", "Publish everywhere"] as const;

export function LandingHero() {
  return (
    <section
      id="intro"
      aria-labelledby="hero-title"
      className="chapter-1 relative -mt-16 overflow-hidden pt-16"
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
        <ul
          aria-label="Every video is"
          className="mt-9 flex flex-wrap justify-center gap-x-7 gap-y-2 text-sm text-subtle-foreground"
        >
          {highlights.map((highlight) => (
            <li key={highlight} className="flex items-center gap-2">
              <CheckIcon aria-hidden="true" className="size-4 text-foreground" />
              {highlight}
            </li>
          ))}
        </ul>
      </div>
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 bottom-0 h-[34rem] opacity-[0.28] sm:h-[44rem]"
      >
        <div className="halftone-fade size-full" />
      </div>
      <div className="relative mx-auto mt-12 w-full max-w-[84rem] px-3 pb-20 sm:mt-16 sm:px-6 sm:pb-28">
        <div className="scroll-tilt">
          <EditorMock />
        </div>
      </div>
    </section>
  );
}
