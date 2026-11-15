import {
  BriefcaseBusinessIcon,
  CodeXmlIcon,
  GraduationCapIcon,
  type LucideIcon,
  MegaphoneIcon,
} from "lucide-react";

import { galleryVideos } from "@/config/gallery";
import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";

interface Audience {
  title: string;
  description: string;
  icon: LucideIcon;
  backdrop: string;
}

const audiences: readonly Audience[] = [
  {
    title: "Educators",
    description: "Turn a lesson into a short, narrated explainer students can replay.",
    icon: GraduationCapIcon,
    backdrop: galleryVideos[6].poster,
  },
  {
    title: "Developers and DevRel",
    description: "Explain an API, a release or an architecture without opening an editor.",
    icon: CodeXmlIcon,
    backdrop: galleryVideos[8].poster,
  },
  {
    title: "Marketers",
    description: "Ship feature highlights, launches and tips in every aspect ratio at once.",
    icon: MegaphoneIcon,
    backdrop: galleryVideos[4].poster,
  },
  {
    title: "Founders and teams",
    description: "Keep customers and colleagues up to date with a video a week, not a studio.",
    icon: BriefcaseBusinessIcon,
    backdrop: galleryVideos[1].poster,
  },
];

export function AudienceGrid() {
  return (
    <section id="audiences" aria-labelledby="audience-title" className="chapter-6 py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="audience-title"
          label="Who it is for"
          title={
            <>
              Made for creators who <Mark tone="[--mark:var(--tint-sun)]">rely on clarity</Mark>
            </>
          }
          description="Anyone who explains things for a living, and would rather spend the time on the idea than on the edit."
        />
        <ul aria-label="Audiences" className="mt-14 grid gap-4 sm:mt-20 sm:gap-5 md:grid-cols-2">
          {audiences.map((audience) => (
            <li
              key={audience.title}
              className="theme-night group relative flex aspect-[16/10] flex-col justify-end overflow-hidden rounded-3xl bg-ink text-foreground sm:aspect-[16/9]"
            >
              <span
                aria-hidden="true"
                style={{ backgroundImage: `url(${audience.backdrop})` }}
                className="absolute inset-0 bg-cover bg-center opacity-55 transition-[opacity,transform] duration-700 ease-out group-hover:scale-105 group-hover:opacity-70 motion-reduce:transition-none"
              />
              <span
                aria-hidden="true"
                className="absolute inset-0 bg-gradient-to-t from-ink via-ink/40 to-ink/10"
              />
              <audience.icon
                aria-hidden="true"
                className="absolute top-5 left-5 size-6 text-foreground sm:top-6 sm:left-6"
              />
              <div className="scroll-wipe relative flex flex-col items-start p-5 sm:p-6">
                <h3 className="type-display bg-tint-lime px-3.5 py-2 text-2xl tracking-[-0.03em] text-brand-foreground sm:text-3xl">
                  {audience.title}
                </h3>
                <p className="max-w-md bg-ink px-3.5 py-2.5 text-sm text-foreground sm:text-base">
                  {audience.description}
                </p>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
