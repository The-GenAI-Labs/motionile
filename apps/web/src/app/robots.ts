import type { MetadataRoute } from "next";

import { crawlerDisallowedPaths } from "@/config/navigation";
import { siteConfig } from "@/config/site";
import { indexableDeployment } from "@/lib/seo/metadata";

export default function robots(): MetadataRoute.Robots {
  if (!indexableDeployment) {
    return { rules: [{ userAgent: "*", disallow: "/" }] };
  }
  return {
    rules: [{ userAgent: "*", allow: "/", disallow: [...crawlerDisallowedPaths] }],
    sitemap: `${siteConfig.url}/sitemap.xml`,
    host: siteConfig.url,
  };
}
