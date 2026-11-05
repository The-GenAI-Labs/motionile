import { PageHeader } from "@/components/shared/page-header";
import { MessagesInbox } from "@/features/admin-support/components/messages-inbox";
import { SupportNav } from "@/features/admin-support/components/support-nav";
import { adminSupportPaths } from "@/features/admin-support/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Support inbox",
  description:
    "Read the messages people sent through the Motionile contact form and mark them handled or as spam.",
  path: adminSupportPaths.root,
  noIndex: true,
});

export default async function AdminSupportPage() {
  await requirePermissions(["support.read"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Support"
        description="Contact form messages. Each one was also emailed to the support address."
      />
      <SupportNav current="inbox" />
      <MessagesInbox />
    </div>
  );
}
