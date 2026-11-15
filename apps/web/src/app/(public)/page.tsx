import type { Metadata } from "next";

import { siteConfig } from "@/config/site";
import { AudienceGrid } from "@/features/marketing/components/audience-grid";
import { ChannelBoard } from "@/features/marketing/components/channel-board";
import { FeatureTracks } from "@/features/marketing/components/feature-tracks";
import { FinalCta } from "@/features/marketing/components/final-cta";
import { GalleryTeaser } from "@/features/marketing/components/gallery-teaser";
import { HowItWorks } from "@/features/marketing/components/how-it-works";
import { LandingHero } from "@/features/marketing/components/landing-hero";
import { PageScrubber } from "@/features/marketing/components/page-scrubber";
import { TopicShowcase } from "@/features/marketing/components/topic-showcase";
import { posterDisplay } from "@/lib/fonts/poster";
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
    <div className={`chapter-scope ${posterDisplay.variable}`}>
      <JsonLd
        data={[buildOrganizationJsonLd(), buildWebSiteJsonLd(), buildSoftwareApplicationJsonLd()]}
      />
      <LandingHero />
      <ChannelBoard title="Publish to every channel your audience uses" className="chapter-2" />
      <FeatureTracks />
      <HowItWorks />
      <GalleryTeaser />
      <AudienceGrid />
      <TopicShowcase />
      <FinalCta />
      <PageScrubber />
    </div>
  );
}
