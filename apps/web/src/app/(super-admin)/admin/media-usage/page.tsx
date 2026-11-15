import { PageHeader } from "@/components/shared/page-header";
import { MediaUsagePanel } from "@/features/admin-media/components/media-usage-panel";
import { adminMediaPaths } from "@/features/admin-media/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Media usage",
  description:
    "See how many scene images were generated and how many stock searches ran, per provider, with the provider cost.",
  path: adminMediaPaths.usage,
  noIndex: true,
});

export default async function AdminMediaUsagePage() {
  await requirePermissions(["media.usage.read"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Media usage"
        description="Scene image generation and stock media searches by provider."
      />
      <MediaUsagePanel />
    </div>
  );
}
