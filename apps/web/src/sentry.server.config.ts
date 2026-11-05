import * as Sentry from "@sentry/nextjs";

import { env } from "@/config/env";
import { initErrorTracking } from "@/lib/error-tracking/options";

initErrorTracking(Sentry.init, env);
