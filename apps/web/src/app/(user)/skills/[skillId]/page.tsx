import { SkillDetail } from "@/features/skills/components/skill-detail";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Skill",
  description:
    "See one of your Motionile skills: its safety scan result and reasons, whether it is enabled, and actions to edit, export or delete it.",
  path: "/skills",
  noIndex: true,
});

interface SkillPageProps {
  params: Promise<{ skillId: string }>;
}

export default async function SkillPage({ params }: SkillPageProps) {
  const skillId = uuidParam((await params).skillId);
  return <SkillDetail skillId={skillId} />;
}
