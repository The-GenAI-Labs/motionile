import { PageHeader } from "@/components/shared/page-header";
import { FlaggedQueue } from "@/features/admin-skill-reviews/components/flagged-queue";
import { adminSkillReviewPaths } from "@/features/admin-skill-reviews/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Skill reviews",
  description:
    "Review user skill versions that failed the safety scan, read their reasons and text, and release false positives with an audited reason.",
  path: adminSkillReviewPaths.root,
  noIndex: true,
});

export default async function AdminSkillReviewsPage() {
  await requirePermissions(["skills.manage"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Skill reviews"
        description="User skill versions held back by the safety scan. A flagged version is never used until you release it."
      />
      <FlaggedQueue />
    </div>
  );
}
