import { ArrowRightIcon, PlayIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";
import { siteConfig } from "@/config/site";
import { Eyebrow } from "@/features/marketing/components/section-heading";
import { StudioPreview } from "@/features/marketing/components/studio-preview";
import { displaySerif } from "@/lib/fonts/display";

const highlights = ["Narrated", "Animated", "16:9, 9:16 and 1:1", "Publish everywhere"] as const;

export function LandingHero() {
  return (
    <section
      aria-labelledby="hero-title"
      className={`relative -mt-16 overflow-hidden pt-16 ${displaySerif.variable}`}
    >
      <div
        aria-hidden="true"
        className="bg-grid-lines absolute inset-0 [mask-image:radial-gradient(ellipse_at_top,black_20%,transparent_70%)]"
      />
      <div
        aria-hidden="true"
        className="glow-pulse absolute -top-48 left-1/2 h-[36rem] w-[60rem] max-w-[140vw] -translate-x-1/2 rounded-full bg-brand/30 blur-[140px]"
      />
      <div className="relative mx-auto flex w-full max-w-7xl flex-col items-center px-4 pt-10 pb-24 text-center sm:px-6 sm:pt-14">
        <Eyebrow>AI explainer video studio</Eyebrow>
        <h1
          id="hero-title"
          className="mt-6 text-[clamp(2.5rem,5.4vw,5rem)] leading-[1.02] font-semibold tracking-[-0.045em] text-balance sm:text-pretty"
        >
          <span className="block sm:whitespace-nowrap">Create stunning explainer videos</span>{" "}
          <span className="block bg-gradient-to-r from-brand via-brand-strong to-brand bg-clip-text pr-[0.08em] pb-[0.06em] font-display text-[1.12em] leading-[0.95] font-normal tracking-[-0.02em] text-transparent italic">
            from one question
          </span>
        </h1>
        <p className="mt-5 max-w-2xl text-lg text-pretty text-subtle-foreground sm:text-xl">
          {siteConfig.tagline} {siteConfig.name} plans the storyboard, records the narration,
          animates every scene and renders it for every channel.
        </p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <Link
            href={publicAuthLinks.getStarted.href}
            prefetch={false}
            className={buttonVariants({ variant: "brand", size: "pill" })}
          >
            Start creating
            <ArrowRightIcon aria-hidden="true" />
          </Link>
          <Link href="/explore" className={buttonVariants({ variant: "glass", size: "pill" })}>
            <PlayIcon aria-hidden="true" />
            Explore the gallery
          </Link>
        </div>
        <ul
          aria-label="Every video is"
          className="mt-8 flex flex-wrap justify-center gap-x-6 gap-y-2 text-sm text-muted-foreground"
        >
          {highlights.map((highlight) => (
            <li key={highlight} className="flex items-center gap-2">
              <span aria-hidden="true" className="size-1 rounded-full bg-brand" />
              {highlight}
            </li>
          ))}
        </ul>
        <div className="mt-14 w-full sm:mt-16">
          <StudioPreview />
        </div>
      </div>
    </section>
  );
}
