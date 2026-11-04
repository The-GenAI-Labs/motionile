import { PageHeader } from "@/components/shared/page-header";
import { StatisticsPanel } from "@/features/admin-publishing/components/statistics-panel";
import { adminPublishingPaths } from "@/features/admin-publishing/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Publishing statistics",
  description:
    "See the success rate, the average time to publish and the credits charged for every connected platform over the last weeks.",
  path: adminPublishingPaths.statistics,
  noIndex: true,
});

export default async function AdminPublishingStatisticsPage() {
  await requirePermissions(["publishing.read_all"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Publishing statistics"
        description="How reliably each platform publishes, how long it takes and what it costs."
      />
      <StatisticsPanel />
    </div>
  );
}
