import { PageHeader } from "@/components/shared/page-header";
import { NewSkillForm } from "@/features/skills/components/skill-form";
import { emptySkillForm } from "@/features/skills/schemas/skills.schema";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "New skill",
  description:
    "Write a Motionile skill with a name, a description, a layer and Markdown instructions, and check it against the skill rules while you type.",
  path: "/skills/new",
  noIndex: true,
});

export default function NewSkillPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="New skill"
        description="Write the instructions, add reference files and watch the live checks. Saving starts the safety scan."
      />
      <NewSkillForm initialValues={emptySkillForm} />
    </div>
  );
}
