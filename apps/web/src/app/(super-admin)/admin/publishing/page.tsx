import { PageHeader } from "@/components/shared/page-header";
import { MonitorTable } from "@/features/admin-publishing/components/monitor-table";
import { adminPublishingPaths } from "@/features/admin-publishing/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Publishing monitor",
  description:
    "Watch every user's publications to connected platforms, find the failed ones and those with an unknown outcome, and run a stuck post again.",
  path: adminPublishingPaths.root,
  noIndex: true,
});

export default async function AdminPublishingPage() {
  await requirePermissions(["publishing.read_all"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Publishing monitor"
        description="Publications of every user. Filter for failed posts and unknown outcomes, then inspect a publication to see attempts and classified errors."
      />
      <MonitorTable />
    </div>
  );
}
