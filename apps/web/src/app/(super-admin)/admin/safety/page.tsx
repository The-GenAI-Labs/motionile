import { PageHeader } from "@/components/shared/page-header";
import { ReviewsQueue } from "@/features/admin-safety/components/reviews-queue";
import { adminSafetyPaths } from "@/features/admin-safety/paths";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Safety reviews",
  description:
    "Review held requests, generated outputs and other content that Motionile's safety checks flagged, then approve or reject it.",
  path: adminSafetyPaths.root,
  noIndex: true,
});

export default async function AdminSafetyPage() {
  await requirePermissions(["safety.review"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Safety reviews"
        description="Content the moderation, prompt-injection, likeness and upload checks could not decide alone. Approving releases a held video; rejecting stops it and returns its credits."
      />
      <ReviewsQueue />
    </div>
  );
}
