import { PageHeader } from "@/components/shared/page-header";
import { BrandEditorLoader } from "@/features/brand/components/brand-editor";
import { BRAND_FONTS_STYLESHEET } from "@/features/brand/fonts";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata = buildMetadata({
  title: "New brand profile",
  description:
    "Create a Motionile brand profile with your palette, fonts, caption style, end card, hashtags, banned words and pronunciations, and preview it in every aspect ratio.",
  path: "/brand/new",
  noIndex: true,
});

export default function NewBrandProfilePage() {
  return (
    <div className="space-y-8">
      <link rel="stylesheet" href={BRAND_FONTS_STYLESHEET} precedence="default" />
      <PageHeader
        title="New brand profile"
        description="Set up the look and voice of your videos. You can add a logo after you create the profile."
      />
      <BrandEditorLoader profileId={null} />
    </div>
  );
}
