import Link from "next/link";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { MessageDetailView } from "@/features/admin-support/components/message-detail";
import { adminSupportPaths } from "@/features/admin-support/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Support message",
  description: "Read one contact form message, reply by email and mark it handled or as spam.",
  path: adminSupportPaths.root,
  noIndex: true,
});

export default async function AdminSupportMessagePage({
  params,
}: {
  params: Promise<{ messageId: string }>;
}) {
  await requirePermissions(["support.read"]);
  const messageId = uuidParam((await params).messageId);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Support message"
        actions={
          <Button asChild variant="outline">
            <Link href={adminSupportPaths.root}>Back to the inbox</Link>
          </Button>
        }
      />
      <MessageDetailView messageId={messageId} />
    </div>
  );
}
