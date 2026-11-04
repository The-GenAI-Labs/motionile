import Script from "next/script";

import { env } from "@/config/env";
import { buildAnalyticsScript } from "@/lib/analytics/analytics-script";

export function Analytics() {
  const attributes = buildAnalyticsScript(env);
  if (attributes === undefined) {
    return null;
  }
  return <Script strategy="afterInteractive" {...attributes} />;
}
