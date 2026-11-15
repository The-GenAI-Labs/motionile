import { ArrowRightIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { galleryVideos } from "@/config/gallery";
import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";
import { GalleryTile } from "@/features/marketing/components/gallery-tile";

const arc = [
  {
    drift: "lg:[--drift-from:6rem] lg:[--drift-to:-2rem]",
    tilt: "lg:translate-y-10 lg:-rotate-6",
  },
  {
    drift: "lg:[--drift-from:3rem] lg:[--drift-to:-4rem]",
    tilt: "lg:-rotate-2",
  },
  {
    drift: "lg:[--drift-from:3rem] lg:[--drift-to:-4rem]",
    tilt: "lg:rotate-2",
  },
  {
    drift: "lg:[--drift-from:6rem] lg:[--drift-to:-2rem]",
    tilt: "lg:translate-y-10 lg:rotate-6",
  },
] as const;

export function GalleryTeaser() {
  const videos = galleryVideos.slice(0, 4);
  return (
    <section
      id="gallery"
      aria-labelledby="gallery-teaser-title"
      className="chapter-5 overflow-hidden py-20 sm:py-28"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="gallery-teaser-title"
          label="Gallery"
          title={
            <>
              See ideas <Mark tone="[--mark:var(--tint-peach)]">come alive</Mark>
            </>
          }
          description="Hover a preview to play it. Each one starts as a single question."
          action={
            <Link href="/explore" className={buttonVariants({ variant: "outline", size: "pill" })}>
              Explore the full gallery
              <ArrowRightIcon aria-hidden="true" />
            </Link>
          }
        />
        <div className="mt-14 grid grid-cols-2 gap-3 sm:mt-20 sm:gap-5 lg:grid-cols-4 lg:pb-12">
          {videos.map((video, index) => (
            <div
              key={video.id}
              className={`scroll-drift [--drift-from:0rem] [--drift-to:0rem] ${arc[index]?.drift ?? ""}`}
            >
              <div
                className={`transition-transform duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] hover:translate-y-0 hover:rotate-0 motion-reduce:transition-none ${arc[index]?.tilt ?? ""}`}
              >
                <GalleryTile video={video} index={index} mediaClassName="aspect-[3/4]" />
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
