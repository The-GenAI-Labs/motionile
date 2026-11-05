import Link from "next/link";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { ReportDetailView } from "@/features/admin-moderation/components/report-detail";
import { adminModerationPaths } from "@/features/admin-moderation/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Report",
  description:
    "Inspect one content report with its shared video and owner, and take an audited moderation action.",
  path: adminModerationPaths.root,
  noIndex: true,
});

export default async function AdminReportPage({
  params,
}: {
  params: Promise<{ reportId: string }>;
}) {
  await requirePermissions(["moderation.manage"]);
  const reportId = uuidParam((await params).reportId);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Report"
        actions={
          <Button asChild variant="outline">
            <Link href={adminModerationPaths.root}>Back to the queue</Link>
          </Button>
        }
      />
      <ReportDetailView reportId={reportId} />
    </div>
  );
}
