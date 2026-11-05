import Link from "next/link";
import { notFound } from "next/navigation";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { PublicSummaryEditor } from "@/features/admin-skills/components/public-summary-editor";
import { adminSkillsPaths } from "@/features/admin-skills/paths";
import { skillSlugSchema } from "@/features/admin-skills/schemas/admin-skills.schema";
import { requirePermissions } from "@/lib/auth/require-permissions";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Public skill summary",
  description:
    "Review and edit the public summary that MCP clients see instead of a Motionile system skill version.",
  path: adminSkillsPaths.root,
  noIndex: true,
});

interface PublicSummaryPageProps {
  params: Promise<{ slug: string; versionId: string }>;
}

export default async function PublicSummaryPage({ params }: PublicSummaryPageProps) {
  await requirePermissions(["skills.manage"]);
  const values = await params;
  const slug = skillSlugSchema.safeParse(values.slug);
  if (!slug.success) {
    notFound();
  }
  const versionId = uuidParam(values.versionId);
  return (
    <div className="space-y-8">
      <PageHeader
        title={slug.data}
        description="System skill text never leaves the server; MCP clients only see this reviewed summary."
        actions={
          <Button asChild variant="outline">
            <Link href={{ pathname: adminSkillsPaths.skill(slug.data) }}>Back to the skill</Link>
          </Button>
        }
      />
      <PublicSummaryEditor summaryRef={{ slug: slug.data, versionId }} />
    </div>
  );
}
