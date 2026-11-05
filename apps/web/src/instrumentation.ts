import type { Instrumentation } from "next";

import { env } from "@/config/env";
import { isErrorTrackingEnabled } from "@/lib/error-tracking/options";

export async function register(): Promise<void> {
  if (!isErrorTrackingEnabled(env)) {
    return;
  }
  if (process.env.NEXT_RUNTIME === "nodejs") {
    await import("./sentry.server.config");
  }
  if (process.env.NEXT_RUNTIME === "edge") {
    await import("./sentry.edge.config");
  }
}

export const onRequestError: Instrumentation.onRequestError = async (error, request, context) => {
  if (!isErrorTrackingEnabled(env)) {
    return;
  }
  const Sentry = await import("@sentry/nextjs");
  Sentry.captureRequestError(error, request, context);
};
