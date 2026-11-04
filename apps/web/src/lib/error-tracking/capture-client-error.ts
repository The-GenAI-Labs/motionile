import { env } from "@/config/env";

import { isErrorTrackingEnabled } from "./options";

export const captureClientError = async (error: unknown): Promise<void> => {
  if (!isErrorTrackingEnabled(env)) {
    return;
  }
  const Sentry = await import("@sentry/nextjs");
  Sentry.captureException(error);
};
