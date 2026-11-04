import { env } from "@/config/env";
import { buildErrorTrackingOptions } from "@/lib/error-tracking/options";

const loadErrorTracking = () => {
  const options = buildErrorTrackingOptions(env);
  if (options === undefined) {
    return undefined;
  }
  return import("@sentry/nextjs").then((Sentry) => {
    Sentry.init(options);
    return Sentry;
  });
};

const errorTracking = loadErrorTracking();

export const onRouterTransitionStart = (href: string, navigationType: string): void => {
  void errorTracking?.then((Sentry) => {
    Sentry.captureRouterTransitionStart(href, navigationType);
  });
};
