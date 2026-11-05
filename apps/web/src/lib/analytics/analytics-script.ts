import type { PublicEnv } from "@/config/env-schema";

export interface AnalyticsScriptAttributes {
  src: string;
  "data-website-id": string;
  "data-domains": string;
  "data-exclude-search": "true";
  "data-exclude-hash": "true";
}

export const buildAnalyticsScript = (
  publicEnv: Pick<
    PublicEnv,
    "NEXT_PUBLIC_ANALYTICS_SRC" | "NEXT_PUBLIC_ANALYTICS_WEBSITE_ID" | "NEXT_PUBLIC_SITE_URL"
  >,
): AnalyticsScriptAttributes | undefined => {
  const src = publicEnv.NEXT_PUBLIC_ANALYTICS_SRC;
  const websiteId = publicEnv.NEXT_PUBLIC_ANALYTICS_WEBSITE_ID;
  if (src === undefined || websiteId === undefined) {
    return undefined;
  }
  return {
    src,
    "data-website-id": websiteId,
    "data-domains": new URL(publicEnv.NEXT_PUBLIC_SITE_URL).hostname,
    "data-exclude-search": "true",
    "data-exclude-hash": "true",
  };
};
