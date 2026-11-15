import { ArrowRightIcon, ArrowUpIcon, PlayIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";
import { siteConfig } from "@/config/site";
import { RecutFrame } from "@/features/marketing/components/recut-frame";

const highlights = ["Narrated", "Animated", "16:9, 9:16 and 1:1", "Publish everywhere"] as const;

export function LandingHero() {
  return (
    <section
      id="intro"
      aria-labelledby="hero-title"
      className="chapter-1 panel-cobalt grain -mt-16 flex min-h-svh flex-col overflow-hidden pt-16"
    >
      <div className="mx-auto grid w-full max-w-7xl flex-1 items-center gap-12 px-4 py-12 sm:px-6 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)] lg:gap-16 lg:py-16">
        <div className="@container flex flex-col gap-8">
          <h1 id="hero-title" className="type-poster text-[14.2cqw] whitespace-nowrap">
            <span className="block">Create stunning</span>{" "}
            <span className="block">explainer videos</span>{" "}
            <span className="mt-[0.12em] flex items-center justify-between gap-[0.2em] rounded-full border-2 border-foreground/70 py-[0.07em] pr-[0.09em] pl-[0.28em]">
              <span className="type-wide flex items-center text-[0.5em] leading-none font-medium tracking-[-0.03em] normal-case">
                from one question
                <span
                  aria-hidden="true"
                  className="auth-caret ml-[0.12em] inline-block h-[1.1em] w-[0.07em] bg-brand"
                />
              </span>
              <span
                aria-hidden="true"
                className="grid size-[0.62em] shrink-0 place-items-center rounded-full bg-brand text-brand-foreground"
              >
                <ArrowUpIcon className="size-[0.3em]" strokeWidth={3} />
              </span>
            </span>
          </h1>
          <p className="max-w-2xl text-lg text-pretty text-foreground/85 sm:text-xl">
            {siteConfig.tagline} {siteConfig.name} plans the storyboard, records the narration,
            animates every scene and renders it for every channel.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link
              href={publicAuthLinks.getStarted.href}
              prefetch={false}
              className={buttonVariants({ size: "pill-lg" })}
            >
              Start creating
              <ArrowRightIcon aria-hidden="true" />
            </Link>
            <Link href="/explore" className={buttonVariants({ variant: "glass", size: "pill-lg" })}>
              <PlayIcon aria-hidden="true" />
              Explore the gallery
            </Link>
          </div>
          <ul
            aria-label="Every video is"
            className="grid grid-cols-2 border-t border-foreground/20 sm:grid-cols-4"
          >
            {highlights.map((highlight) => (
              <li key={highlight} className="type-wide flex items-center gap-2.5 pt-4 pr-3 text-xs">
                <span aria-hidden="true" className="size-1.5 shrink-0 bg-brand" />
                {highlight}
              </li>
            ))}
          </ul>
        </div>
        <div className="flex justify-center lg:justify-end">
          <RecutFrame />
        </div>
      </div>
    </section>
  );
}
