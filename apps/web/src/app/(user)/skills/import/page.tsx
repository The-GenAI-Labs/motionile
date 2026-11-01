import { PageHeader } from "@/components/shared/page-header";
import { ImportSkill } from "@/features/skills/components/import-skill";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Import a skill",
  description:
    "Import a skill from a .zip archive in Claude's SKILL.md layout, review the validation report and confirm before anything is saved.",
  path: "/skills/import",
  noIndex: true,
});

export default function ImportSkillPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Import a skill"
        description="Upload a skill archive. You see the validation report first and confirm before anything is saved."
      />
      <ImportSkill />
    </div>
  );
}
