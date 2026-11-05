import { PageHeader } from "@/components/shared/page-header";
import { SupportNav } from "@/features/admin-support/components/support-nav";
import { SuppressionsList } from "@/features/admin-support/components/suppressions-list";
import { adminSupportPaths } from "@/features/admin-support/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Email suppressions",
  description:
    "See the email addresses Motionile no longer mails after bounces or complaints, and add or remove addresses.",
  path: adminSupportPaths.suppressions,
  noIndex: true,
});

export default async function AdminSuppressionsPage() {
  await requirePermissions(["support.read"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Support"
        description="Email addresses that are never mailed because they bounced or complained."
      />
      <SupportNav current="suppressions" />
      <SuppressionsList />
    </div>
  );
}
