import { PageHeader } from "@/components/shared/page-header";
import { ReportsQueue } from "@/features/admin-moderation/components/reports-queue";
import { adminModerationPaths } from "@/features/admin-moderation/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Moderation",
  description:
    "Review reports about shared videos, voices and unusual account activity, then disable links, suspend owners, apply limits or dismiss.",
  path: adminModerationPaths.root,
  noIndex: true,
});

export default async function AdminModerationPage() {
  await requirePermissions(["moderation.manage"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Moderation"
        description="Reports from share pages, the voices page and the job-velocity check. Every action is audited and the owner is told the reason."
      />
      <ReportsQueue />
    </div>
  );
}
