import type { Metadata } from "next";

import { siteConfig } from "@/config/site";
import { AudienceGrid } from "@/features/marketing/components/audience-grid";
import { ChannelMarquee } from "@/features/marketing/components/channel-marquee";
import { FeatureBento } from "@/features/marketing/components/feature-bento";
import { FinalCta } from "@/features/marketing/components/final-cta";
import { GalleryTeaser } from "@/features/marketing/components/gallery-teaser";
import { HowItWorks } from "@/features/marketing/components/how-it-works";
import { LandingHero } from "@/features/marketing/components/landing-hero";
import { TopicShowcase } from "@/features/marketing/components/topic-showcase";
import {
  buildOrganizationJsonLd,
  buildSoftwareApplicationJsonLd,
  buildWebSiteJsonLd,
  JsonLd,
} from "@/lib/seo/json-ld";
import { buildMetadata } from "@/lib/seo/metadata";

export const metadata: Metadata = buildMetadata({
  description: siteConfig.description,
  path: "/",
});

export default function HomePage() {
  return (
    <>
      <JsonLd
        data={[buildOrganizationJsonLd(), buildWebSiteJsonLd(), buildSoftwareApplicationJsonLd()]}
      />
      <LandingHero />
      <ChannelMarquee title="Publish to every channel your audience uses" />
      <FeatureBento />
      <HowItWorks />
      <GalleryTeaser />
      <AudienceGrid />
      <TopicShowcase />
      <FinalCta />
    </>
  );
}
