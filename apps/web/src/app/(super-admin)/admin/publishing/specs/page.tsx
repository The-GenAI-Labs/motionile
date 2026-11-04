import { PageHeader } from "@/components/shared/page-header";
import { SpecsManager } from "@/features/admin-publishing/components/specs-manager";
import { adminPublishingPaths } from "@/features/admin-publishing/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Platform specifications",
  description:
    "Edit the limits, rate limits and availability of each publishing platform, and record when they were last verified against the official documentation.",
  path: adminPublishingPaths.specs,
  noIndex: true,
});

export default async function AdminPlatformSpecsPage() {
  await requirePermissions(["publishing.specs.manage"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Platform specifications"
        description="Limits come only from official platform documentation. Record the day you verified them whenever you change a value."
      />
      <SpecsManager />
    </div>
  );
}
