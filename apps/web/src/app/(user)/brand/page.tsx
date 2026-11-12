import Link from "next/link";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { BrandProfileList } from "@/features/brand/components/brand-profile-list";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "Brand",
  description:
    "Keep your Motionile brand profiles: colours checked for contrast, fonts, logo, intro, watermark, caption style, end card, hashtags, banned words and pronunciations.",
  path: "/brand",
  noIndex: true,
});

export default function BrandPage() {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Brand"
        description="Brand profiles give your videos a consistent look and voice. Your default profile is used unless you choose another when you create a video."
        actions={
          <Button asChild>
            <Link href="/brand/new">New profile</Link>
          </Button>
        }
      />
      <BrandProfileList />
    </div>
  );
}
