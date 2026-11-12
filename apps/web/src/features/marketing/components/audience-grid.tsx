import {
  BriefcaseBusinessIcon,
  CodeXmlIcon,
  GraduationCapIcon,
  type LucideIcon,
  MegaphoneIcon,
} from "lucide-react";

import { Accent, SectionHeading } from "@/features/marketing/components/section-heading";

interface Audience {
  title: string;
  description: string;
  icon: LucideIcon;
}

const audiences: readonly Audience[] = [
  {
    title: "Educators",
    description: "Turn a lesson into a short, narrated explainer students can replay.",
    icon: GraduationCapIcon,
  },
  {
    title: "Developers and DevRel",
    description: "Explain an API, a release or an architecture without opening an editor.",
    icon: CodeXmlIcon,
  },
  {
    title: "Marketers",
    description: "Ship feature highlights, launches and tips in every aspect ratio at once.",
    icon: MegaphoneIcon,
  },
  {
    title: "Founders and teams",
    description: "Keep customers and colleagues up to date with a video a week, not a studio.",
    icon: BriefcaseBusinessIcon,
  },
];

export function AudienceGrid() {
  return (
    <section
      aria-labelledby="audience-title"
      className="border-t border-foreground/10 py-20 sm:py-28"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <SectionHeading
          id="audience-title"
          eyebrow="Who it is for"
          title={
            <>
              Made for creators who <Accent>rely on clarity</Accent>
            </>
          }
          description="Anyone who explains things for a living, and would rather spend the time on the idea than on the edit."
        />
        <ul
          aria-label="Audiences"
          className="mt-16 grid gap-px overflow-hidden rounded-2xl border border-foreground/10 bg-foreground/10 sm:grid-cols-2 lg:grid-cols-4"
        >
          {audiences.map((audience) => (
            <li
              key={audience.title}
              className="scroll-reveal group flex flex-col gap-4 bg-ink p-8 transition-colors hover:bg-surface"
            >
              <audience.icon
                aria-hidden="true"
                className="size-6 text-brand transition-transform duration-300 group-hover:-translate-y-0.5"
              />
              <h3 className="text-lg font-semibold tracking-tight">{audience.title}</h3>
              <p className="text-sm text-subtle-foreground">{audience.description}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
