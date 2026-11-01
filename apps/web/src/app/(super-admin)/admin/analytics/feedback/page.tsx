import { PageHeader } from "@/components/shared/page-header";
import { FeedbackOverviewPanel } from "@/features/admin-jobs/components/feedback-overview";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Video feedback",
  description:
    "Review the ratings, tags and recent comments people leave on finished Motionile videos, without any user details.",
  path: "/admin/analytics/feedback",
  noIndex: true,
});

export default async function AdminFeedbackPage() {
  await requirePermissions(["jobs.read_all"]);
  return (
    <div className="space-y-8">
      <PageHeader
        title="Video feedback"
        description="Ratings, tags and recent comments for the selected range."
      />
      <FeedbackOverviewPanel />
    </div>
  );
}
