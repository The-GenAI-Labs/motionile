import type { Metadata } from "next";

import { siteConfig } from "@/config/site";
import { AudienceGrid } from "@/features/marketing/components/audience-grid";
import { ChannelMarquee } from "@/features/marketing/components/channel-marquee";
import { FeatureReel } from "@/features/marketing/components/feature-reel";
import { FinalCta } from "@/features/marketing/components/final-cta";
import { GalleryTeaser } from "@/features/marketing/components/gallery-teaser";
import { HowItWorks } from "@/features/marketing/components/how-it-works";
import { LandingHero } from "@/features/marketing/components/landing-hero";
import { TopicShowcase } from "@/features/marketing/components/topic-showcase";
import { displaySerif } from "@/lib/fonts/display";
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
    <div className={displaySerif.variable}>
      <JsonLd
        data={[buildOrganizationJsonLd(), buildWebSiteJsonLd(), buildSoftwareApplicationJsonLd()]}
      />
      <LandingHero />
      <ChannelMarquee title="Publish to every channel your audience uses" serifAccent />
      <FeatureReel />
      <HowItWorks />
      <GalleryTeaser />
      <AudienceGrid />
      <TopicShowcase />
      <FinalCta />
    </div>
  );
}
