import { isLoopbackUrl, type PublicEnv } from "./env-schema";

export const isIndexableDeployment = (publicEnv: Pick<PublicEnv, "VERCEL_ENV">): boolean =>
  publicEnv.VERCEL_ENV === undefined || publicEnv.VERCEL_ENV === "production";

export const deploymentEnvironment = (
  publicEnv: Pick<PublicEnv, "VERCEL_ENV" | "NEXT_PUBLIC_SITE_URL">,
): string => {
  if (publicEnv.VERCEL_ENV !== undefined) {
    return publicEnv.VERCEL_ENV;
  }
  return isLoopbackUrl(publicEnv.NEXT_PUBLIC_SITE_URL) ? "local" : "self-hosted";
};

export const releaseVersion = (
  publicEnv: Pick<PublicEnv, "NEXT_PUBLIC_RELEASE_VERSION" | "VERCEL_GIT_COMMIT_SHA">,
): string | undefined => publicEnv.NEXT_PUBLIC_RELEASE_VERSION ?? publicEnv.VERCEL_GIT_COMMIT_SHA;
