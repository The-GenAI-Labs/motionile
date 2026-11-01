import { PageHeader } from "@/components/shared/page-header";
import { ContextUsagePanel } from "@/features/admin-jobs/components/context-usage";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Usage statistics",
  description:
    "See how often completed Motionile videos used memory, knowledge sources, web search and custom skills, with search provider cost.",
  path: "/admin/analytics/context",
  noIndex: true,
});

export default async function AdminContextUsagePage() {
  await requirePermissions(["jobs.read_all"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Usage statistics"
        description="How often completed videos used memory, knowledge sources, web search and custom skills."
      />
      <ContextUsagePanel />
    </div>
  );
}
