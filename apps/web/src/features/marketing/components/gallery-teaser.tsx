import { ArrowRightIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { galleryVideos } from "@/config/gallery";
import { GalleryTile } from "@/features/marketing/components/gallery-tile";
import { LandingHeading, Serif } from "@/features/marketing/components/landing-heading";

const columns = [
  "lg:[--drift-from:3rem] lg:[--drift-to:-3rem]",
  "lg:mt-24 lg:[--drift-from:7rem] lg:[--drift-to:-7rem]",
  "lg:[--drift-from:1rem] lg:[--drift-to:-5rem]",
  "lg:mt-24 lg:[--drift-from:9rem] lg:[--drift-to:-4rem]",
] as const;

export function GalleryTeaser() {
  const videos = galleryVideos.slice(0, 4);
  return (
    <section aria-labelledby="gallery-teaser-title" className="relative py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <LandingHeading
          id="gallery-teaser-title"
          label="Gallery"
          title={
            <>
              See ideas <Serif>come alive</Serif>
            </>
          }
          description="Hover a preview to play it. Each one starts as a single question."
          action={
            <Link href="/explore" className={buttonVariants({ variant: "glass", size: "pill" })}>
              Explore the full gallery
              <ArrowRightIcon aria-hidden="true" />
            </Link>
          }
        />
        <div className="mt-14 grid grid-cols-2 gap-3 sm:mt-20 sm:gap-5 lg:grid-cols-4">
          {videos.map((video, index) => (
            <div
              key={video.id}
              className={`scroll-drift [--drift-from:0rem] [--drift-to:0rem] ${columns[index] ?? ""}`}
            >
              <GalleryTile video={video} index={index} mediaClassName="aspect-[3/5]" />
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
