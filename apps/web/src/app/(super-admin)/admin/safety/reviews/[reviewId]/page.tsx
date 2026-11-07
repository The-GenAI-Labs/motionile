import Link from "next/link";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { ReviewDetailView } from "@/features/admin-safety/components/review-detail";
import { adminSafetyPaths } from "@/features/admin-safety/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Safety review",
  description:
    "Inspect one safety review with its check, decision and the account's safety history, and approve or reject it.",
  path: adminSafetyPaths.root,
  noIndex: true,
});

export default async function AdminSafetyReviewPage({
  params,
}: {
  params: Promise<{ reviewId: string }>;
}) {
  await requirePermissions(["safety.review"]);
  const reviewId = uuidParam((await params).reviewId);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Safety review"
        actions={
          <Button asChild variant="outline">
            <Link href={adminSafetyPaths.root}>Back to the queue</Link>
          </Button>
        }
      />
      <ReviewDetailView reviewId={reviewId} />
    </div>
  );
}
