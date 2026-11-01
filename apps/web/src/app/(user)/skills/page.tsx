import Link from "next/link";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { SkillsOverview } from "@/features/skills/components/skills-overview";
import { skillsPaths } from "@/features/skills/paths";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Skills",
  description:
    "Write your own Motionile skills or import them from Claude's SKILL.md format, see how each one fared in the safety scan and choose which ones shape your videos.",
  path: "/skills",
  noIndex: true,
});

export default function SkillsPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Skills"
        description="Skills teach Motionile your style, techniques and subjects. Every version is scanned before a video can use it."
        actions={
          <>
            <Button asChild variant="outline">
              <Link href={skillsPaths.import}>Import skill</Link>
            </Button>
            <Button asChild>
              <Link href={skillsPaths.new}>New skill</Link>
            </Button>
          </>
        }
      />
      <SkillsOverview />
    </div>
  );
}
