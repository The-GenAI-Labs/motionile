import { PageHeader } from "@/components/shared/page-header";
import { SafetyStatisticsPanel } from "@/features/admin-safety/components/safety-statistics";
import { adminSafetyPaths } from "@/features/admin-safety/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Safety statistics",
  description:
    "Count the safety decisions by check, moderation category and outcome, with open reviews and provider outages.",
  path: adminSafetyPaths.statistics,
  noIndex: true,
});

export default async function AdminSafetyStatisticsPage() {
  await requirePermissions(["safety.review"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Safety statistics"
        description="How often each check allowed, held or blocked content, and how often a check was unavailable."
      />
      <SafetyStatisticsPanel />
    </div>
  );
}
