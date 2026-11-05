import { isIndexableDeployment } from "./deployment";
import type { PublicEnv } from "./env-schema";
import type { SecurityHeaderOptions } from "./security-headers";

export const securityHeaderOptionsFrom = (
  publicEnv: PublicEnv,
  isDevelopment: boolean,
): SecurityHeaderOptions => ({
  isDevelopment,
  siteUrl: publicEnv.NEXT_PUBLIC_SITE_URL,
  apiUrl: publicEnv.NEXT_PUBLIC_API_URL,
  cdnUrl: publicEnv.NEXT_PUBLIC_CDN_URL,
  mediaOrigin: publicEnv.NEXT_PUBLIC_MEDIA_ORIGIN,
  errorTrackingDsn: publicEnv.NEXT_PUBLIC_SENTRY_DSN,
  analyticsScriptUrl: publicEnv.NEXT_PUBLIC_ANALYTICS_SRC,
  noIndex: !isIndexableDeployment(publicEnv),
});
