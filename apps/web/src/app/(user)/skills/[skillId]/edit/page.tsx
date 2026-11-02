import { PageHeader } from "@/components/shared/page-header";
import { EditSkill } from "@/features/skills/components/edit-skill";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Edit skill",
  description:
    "Edit one of your Motionile skills. Saving creates a new version that is scanned before it replaces the one in use.",
  path: "/skills",
  noIndex: true,
});

interface EditSkillPageProps {
  params: Promise<{ skillId: string }>;
}

export default async function EditSkillPage({ params }: EditSkillPageProps) {
  const skillId = uuidParam((await params).skillId);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Edit skill"
        description="Saving creates a new version. The version in use stays until the new one passes the safety scan."
      />
      <EditSkill skillId={skillId} />
    </div>
  );
}
