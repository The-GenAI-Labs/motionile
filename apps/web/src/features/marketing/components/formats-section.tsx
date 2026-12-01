import Image from "next/image";

import { AspectSwitch } from "@/features/marketing/components/aspect-switch";
import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";

const videoTypes = [
  { slug: "educational-explainer", name: "Educational explainer" },
  { slug: "product-demo", name: "Product demo" },
  { slug: "feature-highlight", name: "Feature highlight" },
  { slug: "promo-ad", name: "Promo ad" },
  { slug: "announcement-launch", name: "Announcement and launch" },
  { slug: "tutorial-how-to", name: "Tutorial and how-to" },
  { slug: "tips-listicle", name: "Tips listicle" },
  { slug: "data-story", name: "Data story" },
  { slug: "changelog-recap", name: "Changelog recap" },
  { slug: "event-invite", name: "Event invite" },
  { slug: "quote-card", name: "Quote card" },
] as const;

export function FormatsSection() {
  return (
    <section
      id="formats"
      aria-labelledby="formats-title"
      className="chapter-5 bg-surface py-20 sm:py-28"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="formats-title"
          label="Scene 05 · Formats"
          title={
            <>
              One storyboard. Every <Mark tone="[--mark:var(--tint-sky)]">shape.</Mark>
            </>
          }
          description="Pick the aspect ratio for each channel and the video type that fits the message. The structure, pacing and call to action follow the type."
        />
        <div className="mt-12 grid gap-4 sm:mt-16 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
          <AspectSwitch />
          <div className="rounded-3xl border border-foreground/15 bg-background p-5 sm:p-7">
            <h3 className="text-base font-semibold">Eleven video types</h3>
            <ul aria-label="Video types" className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-3">
              {videoTypes.map((type) => (
                <li
                  key={type.slug}
                  className="flex flex-col gap-2 rounded-2xl border border-foreground/10 bg-surface p-2"
                >
                  <Image
                    src={`/images/formats/${type.slug}.webp`}
                    alt=""
                    width={480}
                    height={270}
                    sizes="(min-width: 1024px) 11rem, 45vw"
                    className="aspect-video w-full rounded-xl object-cover"
                  />
                  <span className="px-1 pb-1 text-sm font-medium">{type.name}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}
