import { ArrowRightIcon, PlayIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { galleryVideos } from "@/config/gallery";
import { publicAuthLinks } from "@/config/navigation";
import { siteConfig } from "@/config/site";
import { HoverVideo } from "@/features/marketing/components/hover-video";
import { Serif } from "@/features/marketing/components/landing-heading";
import { StudioPreview } from "@/features/marketing/components/studio-preview";

const highlights = ["Narrated", "Animated", "16:9, 9:16 and 1:1", "Publish everywhere"] as const;

const floatingRenditions = [
  {
    video: galleryVideos[2],
    aspect: "9:16",
    frame: "top-36 right-[4%] aspect-[9/16] w-48 rotate-[7deg] 2xl:w-56",
    drift: "[--drift-from:2rem] [--drift-to:-9rem]",
  },
  {
    video: galleryVideos[7],
    aspect: "1:1",
    frame: "top-[23rem] right-[21%] aspect-square w-40 -rotate-[8deg] 2xl:w-44",
    drift: "[--drift-from:5rem] [--drift-to:-4rem]",
  },
] as const;

export function LandingHero() {
  return (
    <section aria-labelledby="hero-title" className="relative -mt-16 px-2 pt-2 sm:px-3 sm:pt-3">
      <div className="panel-cobalt grain overflow-hidden rounded-[2rem] px-5 pt-28 pb-48 sm:rounded-[2.75rem] sm:px-10 sm:pt-36 sm:pb-64 lg:pb-80">
        <div aria-hidden="true" className="absolute inset-0 hidden xl:block">
          {floatingRenditions.map((rendition) => (
            <div
              key={rendition.aspect}
              className={`scroll-drift absolute ${rendition.frame} ${rendition.drift}`}
            >
              <HoverVideo
                src={rendition.video.video}
                poster={rendition.video.poster}
                playInView
                className="relative size-full overflow-hidden rounded-3xl border border-foreground/25 bg-ink shadow-2xl shadow-cobalt-deep"
                videoClassName="size-full object-cover"
              >
                <span className="absolute top-3 left-3 rounded-full bg-ink/70 px-2.5 py-1 font-mono text-[0.6875rem] backdrop-blur">
                  {rendition.aspect}
                </span>
              </HoverVideo>
            </div>
          ))}
        </div>
        <div className="relative mx-auto w-full max-w-7xl">
          <h1
            id="hero-title"
            className="max-w-5xl text-[clamp(2.75rem,7.4vw,6.75rem)] leading-[0.96] font-medium tracking-[-0.05em] text-balance"
          >
            <span className="block">Create stunning explainer videos</span>{" "}
            <span className="block pb-[0.08em]">
              <Serif>from one question</Serif>
            </span>
          </h1>
          <div className="mt-8 flex max-w-2xl flex-col gap-8 sm:mt-10">
            <p className="text-lg text-pretty text-foreground/85 sm:text-xl">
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
              <Link
                href="/explore"
                className={buttonVariants({ variant: "glass", size: "pill-lg" })}
              >
                <PlayIcon aria-hidden="true" />
                Explore the gallery
              </Link>
            </div>
            <ul aria-label="Every video is" className="flex flex-wrap gap-2 text-sm">
              {highlights.map((highlight) => (
                <li
                  key={highlight}
                  className="rounded-full border border-foreground/20 bg-ink/30 px-3.5 py-1.5 backdrop-blur"
                >
                  {highlight}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
      <div className="relative mx-auto -mt-36 w-full max-w-6xl px-2 sm:-mt-52 sm:px-6 lg:-mt-64">
        <StudioPreview />
      </div>
    </section>
  );
}
