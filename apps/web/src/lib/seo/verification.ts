import type { Metadata } from "next";

import type { PublicEnv } from "@/config/env-schema";

export const buildSiteVerification = (
  publicEnv: Pick<PublicEnv, "NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION">,
): Pick<Metadata, "verification"> =>
  publicEnv.NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION === undefined
    ? {}
    : { verification: { google: publicEnv.NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION } };
