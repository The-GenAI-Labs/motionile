import { hasBrowserErrorTrackingDsn } from "@/lib/error-tracking/browser-dsn";

const loadErrorTracking = async () => {
  const browser = await import("@/lib/error-tracking/browser");
  return browser.startBrowserErrorTracking() ? browser : undefined;
};

const errorTracking = hasBrowserErrorTrackingDsn() ? loadErrorTracking() : undefined;

export const onRouterTransitionStart = (href: string, navigationType: string): void => {
  void errorTracking?.then((browser) => {
    browser?.captureRouterTransitionStart(href, navigationType);
  });
};
