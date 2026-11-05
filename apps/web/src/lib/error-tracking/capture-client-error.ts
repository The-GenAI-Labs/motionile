import { hasBrowserErrorTrackingDsn } from "./browser-dsn";

export const captureClientError = async (error: unknown): Promise<void> => {
  if (!hasBrowserErrorTrackingDsn()) {
    return;
  }
  const browser = await import("./browser");
  browser.captureException(error);
};
