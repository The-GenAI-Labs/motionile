import { ArrowRightIcon, CheckIcon, SparklesIcon } from "lucide-react";
import Link from "next/link";

import { Mark } from "@/features/marketing/components/chapter-heading";
import { EditorMock } from "@/features/marketing/components/editor-mock";
import { HeroOrbit } from "@/features/marketing/components/hero-orbit";

const highlights = ["Narrated", "Animated", "16:9, 9:16 and 1:1", "Publish everywhere"] as const;

export function LandingHero() {
  return (
    <section
      id="intro"
      aria-labelledby="hero-title"
      className="chapter-1 relative -mt-16 overflow-hidden pt-16"
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-[16rem] h-[44rem] opacity-[0.26] sm:top-[17rem] lg:top-[19rem]"
      >
        <div className="halftone-drift absolute -inset-10">
          <div className="halftone-fade size-full [--halftone-cell:0.8rem] [--halftone-depth:48%]" />
        </div>
      </div>
      <div className="relative mx-auto w-full max-w-[90rem] px-4 pt-6 sm:px-6 sm:pt-10">
        <div className="relative grid min-h-[32rem] place-items-center sm:min-h-[36rem] lg:min-h-[42rem]">
          <HeroOrbit />
          <div className="relative z-10 flex flex-col items-center text-center">
            <h1
              id="hero-title"
              className="type-display max-w-[11ch] text-[clamp(2.75rem,6.6vw,6.5rem)] text-balance sm:max-w-[13ch]"
            >
              The video editor you just <Mark>talk to</Mark>
            </h1>
            <Link
              href="/integrations/mcp"
              className="mt-8 flex items-center gap-2 rounded-full border border-foreground/15 bg-surface py-1.5 pr-4 pl-2 text-sm transition-colors hover:border-foreground/40 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
            >
              <span className="flex items-center gap-1.5 rounded-full bg-tint-lime px-2.5 py-0.5 text-xs font-medium">
                <SparklesIcon aria-hidden="true" className="size-3" />
                New
              </span>
              Works inside Claude and ChatGPT
              <ArrowRightIcon aria-hidden="true" className="size-3.5" />
            </Link>
            <ul
              aria-label="Every video is"
              className="mt-7 flex flex-wrap justify-center gap-x-7 gap-y-2 text-sm text-subtle-foreground"
            >
              {highlights.map((highlight) => (
                <li key={highlight} className="flex items-center gap-2">
                  <CheckIcon aria-hidden="true" className="size-4 text-foreground" />
                  {highlight}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
      <div className="relative mx-auto -mt-6 w-full max-w-[84rem] px-3 pb-20 lg:-mt-20 sm:px-6 sm:pb-28">
        <div className="scroll-tilt">
          <EditorMock />
        </div>
      </div>
    </section>
  );
}
