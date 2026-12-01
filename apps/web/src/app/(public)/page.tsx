import type { Metadata } from "next";

import { siteConfig } from "@/config/site";
import { AskSection } from "@/features/marketing/components/ask-section";
import { AudienceClips } from "@/features/marketing/components/audience-clips";
import { ChannelBoard } from "@/features/marketing/components/channel-board";
import { FaqList } from "@/features/marketing/components/faq-list";
import { FeatureClips } from "@/features/marketing/components/feature-clips";
import { FormatsSection } from "@/features/marketing/components/formats-section";
import { GalleryTeaser } from "@/features/marketing/components/gallery-teaser";
import { LandingHero } from "@/features/marketing/components/landing-hero";
import { PageScrubber } from "@/features/marketing/components/page-scrubber";
import { RenderCta } from "@/features/marketing/components/render-cta";
import { RenderPath } from "@/features/marketing/components/render-path";
import { StoryboardSection } from "@/features/marketing/components/storyboard-section";
import { headlineDisplay } from "@/lib/fonts/headline";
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
    <div className={`chapter-scope ${headlineDisplay.variable}`}>
      <JsonLd
        data={[buildOrganizationJsonLd(), buildWebSiteJsonLd(), buildSoftwareApplicationJsonLd()]}
      />
      <LandingHero />
      <AskSection />
      <StoryboardSection />
      <FeatureClips />
      <FormatsSection />
      <AudienceClips />
      <RenderPath />
      <ChannelBoard title="Publish to every channel your audience uses" />
      <GalleryTeaser />
      <FaqList />
      <RenderCta />
      <PageScrubber />
    </div>
  );
}
