import Link from "next/link";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { PublicationsList } from "@/features/publishing/components/publications/publications-list";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Publications",
  description:
    "Every Motionile video you posted or scheduled to your connected platforms, with its status, live links and credits.",
  path: "/publications",
  noIndex: true,
});

export default function PublicationsPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Publications"
        description="Where your videos were posted, what is scheduled and what needs your attention."
        actions={
          <Button asChild variant="outline">
            <Link href="/library">Your library</Link>
          </Button>
        }
      />
      <PublicationsList />
    </div>
  );
}
