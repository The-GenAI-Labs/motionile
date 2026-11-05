import { captureException, captureRouterTransitionStart, init } from "@sentry/nextjs";

import { env } from "@/config/env";

import { initErrorTracking } from "./options";

export { captureException, captureRouterTransitionStart };

export const startBrowserErrorTracking = (): boolean => initErrorTracking(init, env);
