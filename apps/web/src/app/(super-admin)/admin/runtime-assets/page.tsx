import { PageHeader } from "@/components/shared/page-header";
import { RuntimeAssetsTable } from "@/features/admin-runtime-assets/components/runtime-assets-table";
import { UploadRuntimeAssetDialog } from "@/features/admin-runtime-assets/components/upload-runtime-asset-dialog";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Runtime assets",
  description:
    "Curate the Lottie animations, 3D models, textures and environment maps that Motionile scenes may use, with their licence records.",
  path: "/admin/runtime-assets",
  noIndex: true,
});

export default async function AdminRuntimeAssetsPage() {
  await requirePermissions(["runtime.assets.manage"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Runtime assets"
        description="Curated assets bundled into renders. Only enabled assets are offered to scene generation; disabling one never changes finished videos."
        actions={<UploadRuntimeAssetDialog />}
      />
      <RuntimeAssetsTable />
    </div>
  );
}
