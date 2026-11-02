import Link from "next/link";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { KnowledgeLibrary } from "@/features/knowledge/components/knowledge-library";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Knowledge",
  description:
    "Add web pages and upload documents so Motionile can ground your explainer videos in your own material and cite it.",
  path: "/knowledge",
  noIndex: true,
});

export default function KnowledgePage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Knowledge"
        description="Your own web pages and documents. Choose them when you create a video and Motionile grounds the explainer in them."
        actions={
          <Button asChild>
            <Link href="/create">Create video</Link>
          </Button>
        }
      />
      <KnowledgeLibrary />
    </div>
  );
}
