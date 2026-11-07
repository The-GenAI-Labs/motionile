import { PageHeader } from "@/components/shared/page-header";
import { FontLibrary } from "@/features/admin-brand-fonts/components/font-library";
import { adminBrandFontPaths } from "@/features/admin-brand-fonts/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Font library",
  description:
    "Choose which bundled brand fonts users can pick, in what order, and keep their license details current.",
  path: adminBrandFontPaths.root,
  noIndex: true,
});

export default async function AdminFontsPage() {
  await requirePermissions(["brand.fonts.manage"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Font library"
        description="Fonts bundled with the render runtime. A font that is turned off disappears from the brand editor; profiles that use it fall back to Inter."
      />
      <FontLibrary />
    </div>
  );
}
