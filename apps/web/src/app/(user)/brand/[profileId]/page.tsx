import { PageHeader } from "@/components/shared/page-header";
import { BrandEditorLoader } from "@/features/brand/components/brand-editor";
import { BRAND_FONTS_STYLESHEET } from "@/features/brand/fonts";
import { buildMetadata } from "@/lib/seo/metadata";
import { uuidParam } from "@/lib/utils/route-params";

export const metadata = buildMetadata({
  title: "Edit brand profile",
  description:
    "Edit a Motionile brand profile: logo, colours generated from the logo, fonts with live specimens, intro, watermark, captions, end card and pronunciations you can hear.",
  path: "/brand",
  noIndex: true,
});

interface BrandProfilePageProps {
  params: Promise<{ profileId: string }>;
}

export default async function BrandProfilePage({ params }: BrandProfilePageProps) {
  const profileId = uuidParam((await params).profileId);
  return (
    <div className="space-y-8">
      <link rel="stylesheet" href={BRAND_FONTS_STYLESHEET} precedence="default" />
      <PageHeader
        title="Edit brand profile"
        description="Changes apply to videos you create from now on. Videos you already made keep their look."
      />
      <BrandEditorLoader profileId={profileId} />
    </div>
  );
}
