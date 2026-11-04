import { PageHeader } from "@/components/shared/page-header";
import { MonitorDetail } from "@/features/admin-publishing/components/monitor-detail";
import { adminPublishingPaths } from "@/features/admin-publishing/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Publication detail",
  description:
    "Inspect one publication: the state, attempts, classified errors and checkpoints of every target, without any credentials.",
  path: adminPublishingPaths.root,
  noIndex: true,
});

export default async function AdminPublicationPage({
  params,
}: {
  params: Promise<{ publicationId: string }>;
}) {
  await requirePermissions(["publishing.read_all"]);
  const { publicationId } = await params;
  return (
    <div className="space-y-8">
      <PageHeader
        title="Publication"
        description="State, attempts and classified errors of every target."
      />
      <MonitorDetail publicationId={uuidParam(publicationId)} />
    </div>
  );
}
