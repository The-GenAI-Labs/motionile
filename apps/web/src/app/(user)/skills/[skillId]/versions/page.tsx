import { PageHeader } from "@/components/shared/page-header";
import { VersionsView } from "@/features/skills/components/versions-view";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Skill versions",
  description:
    "Review every version of a Motionile skill with its scan result, compare two versions line by line and roll back to a version that passed.",
  path: "/skills",
  noIndex: true,
});

interface SkillVersionsPageProps {
  params: Promise<{ skillId: string }>;
}

export default async function SkillVersionsPage({ params }: SkillVersionsPageProps) {
  const skillId = uuidParam((await params).skillId);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Versions"
        description="Compare versions and roll back to one that passed the safety scan."
      />
      <VersionsView skillId={skillId} />
    </div>
  );
}
