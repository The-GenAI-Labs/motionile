import { ArrowRightIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { galleryVideos } from "@/config/gallery";
import { GalleryTile } from "@/features/marketing/components/gallery-tile";
import { Accent, SectionHeading } from "@/features/marketing/components/section-heading";

const drift = [
  "[--drift-from:2rem]",
  "[--drift-from:4rem]",
  "[--drift-from:1rem]",
  "[--drift-from:3rem]",
] as const;

export function GalleryTeaser() {
  const videos = galleryVideos.slice(0, 4);
  return (
    <section
      aria-labelledby="gallery-teaser-title"
      className="relative overflow-hidden py-20 sm:py-28"
    >
      <div
        aria-hidden="true"
        className="absolute top-1/3 -left-40 size-[32rem] rounded-full bg-brand/10 blur-[120px]"
      />
      <div className="relative mx-auto w-full max-w-7xl px-4 sm:px-6">
        <SectionHeading
          id="gallery-teaser-title"
          eyebrow="Gallery"
          title={
            <>
              See ideas <Accent>come alive</Accent>
            </>
          }
          description="Hover a preview to play it. Each one starts as a single question."
        />
        <div className="bg-crosshatch mt-16 grid overflow-hidden grid-cols-2 gap-3 rounded-2xl border border-foreground/10 p-3 lg:grid-cols-4">
          {videos.map((video, index) => (
            <div
              key={video.id}
              className={`scroll-drift [--drift-to:-1.5rem] ${drift[index] ?? ""}`}
            >
              <GalleryTile video={video} index={index} mediaClassName="aspect-[3/4]" />
            </div>
          ))}
        </div>
        <div className="mt-10 flex justify-center">
          <Link href="/explore" className={buttonVariants({ variant: "glass", size: "pill" })}>
            Explore the full gallery
            <ArrowRightIcon aria-hidden="true" />
          </Link>
        </div>
      </div>
    </section>
  );
}
