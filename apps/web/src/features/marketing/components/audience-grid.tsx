import {
  BriefcaseBusinessIcon,
  CodeXmlIcon,
  GraduationCapIcon,
  type LucideIcon,
  MegaphoneIcon,
} from "lucide-react";

import { LandingHeading, Serif } from "@/features/marketing/components/landing-heading";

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
    <section aria-labelledby="audience-title" className="py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <LandingHeading
          id="audience-title"
          label="Who it is for"
          title={
            <>
              Made for creators who <Serif>rely on clarity</Serif>
            </>
          }
          description="Anyone who explains things for a living, and would rather spend the time on the idea than on the edit."
        />
        <ul aria-label="Audiences" className="mt-14 border-b border-foreground/15 sm:mt-20">
          {audiences.map((audience) => (
            <li
              key={audience.title}
              className="group relative grid items-center gap-x-10 gap-y-3 overflow-hidden border-t border-foreground/15 px-2 py-8 sm:px-6 sm:py-10 md:grid-cols-[minmax(0,1fr)_minmax(0,24rem)_auto]"
            >
              <span
                aria-hidden="true"
                className="panel-cobalt absolute inset-0 origin-bottom scale-y-0 transition-transform duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:scale-y-100 motion-reduce:transition-none"
              />
              <h3 className="relative text-[clamp(1.75rem,4vw,3.25rem)] leading-none font-medium tracking-[-0.04em] transition-transform duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:translate-x-3 motion-reduce:transition-none">
                {audience.title}
              </h3>
              <p className="relative text-base text-subtle-foreground transition-colors duration-300 group-hover:text-foreground sm:text-lg">
                {audience.description}
              </p>
              <audience.icon
                aria-hidden="true"
                className="relative hidden size-8 text-brand transition-colors duration-300 group-hover:text-foreground md:block"
              />
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
