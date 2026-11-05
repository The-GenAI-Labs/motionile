import type { ErrorEvent, init } from "@sentry/nextjs";

import { deploymentEnvironment, releaseVersion } from "@/config/deployment";
import type { PublicEnv } from "@/config/env-schema";

type ErrorTrackingEnv = Pick<
  PublicEnv,
  | "NEXT_PUBLIC_SENTRY_DSN"
  | "NEXT_PUBLIC_SITE_URL"
  | "NEXT_PUBLIC_RELEASE_VERSION"
  | "VERCEL_ENV"
  | "VERCEL_GIT_COMMIT_SHA"
>;

type SentryOptions = NonNullable<Parameters<typeof init>[0]>;

type DataCollection = NonNullable<SentryOptions["dataCollection"]>;

export const PRIVATE_DATA_COLLECTION: DataCollection = {
  userInfo: false,
  cookies: false,
  httpHeaders: false,
  httpBodies: [],
  urlQueryParams: false,
  stackFrameVariables: false,
  graphQL: { document: false, variables: false },
  genAI: { inputs: false, outputs: false },
  databaseQueryData: false,
  queues: false,
};

export interface ErrorTrackingOptions {
  dsn: string;
  environment: string;
  release?: string;
  tracesSampleRate: 0;
  dataCollection: DataCollection;
  beforeSend: (event: ErrorEvent) => ErrorEvent;
}

const withoutQueryOrFragment = (url: string): string => url.split(/[?#]/, 1)[0] ?? "";

export const scrubEvent = (event: ErrorEvent): ErrorEvent => {
  delete event.user;
  const request = event.request;
  if (request !== undefined) {
    delete request.cookies;
    delete request.headers;
    delete request.data;
    delete request.query_string;
    if (request.url !== undefined) {
      request.url = withoutQueryOrFragment(request.url);
    }
  }
  return event;
};

export const isErrorTrackingEnabled = (publicEnv: Pick<PublicEnv, "NEXT_PUBLIC_SENTRY_DSN">) =>
  publicEnv.NEXT_PUBLIC_SENTRY_DSN !== undefined;

export const buildErrorTrackingOptions = (
  publicEnv: ErrorTrackingEnv,
): ErrorTrackingOptions | undefined => {
  const dsn = publicEnv.NEXT_PUBLIC_SENTRY_DSN;
  if (dsn === undefined) {
    return undefined;
  }
  const release = releaseVersion(publicEnv);
  return {
    dsn,
    environment: deploymentEnvironment(publicEnv),
    ...(release === undefined ? {} : { release }),
    tracesSampleRate: 0,
    dataCollection: PRIVATE_DATA_COLLECTION,
    beforeSend: scrubEvent,
  };
};

export const initErrorTracking = (
  init: (options: ErrorTrackingOptions) => unknown,
  publicEnv: ErrorTrackingEnv,
): boolean => {
  const options = buildErrorTrackingOptions(publicEnv);
  if (options === undefined) {
    return false;
  }
  init(options);
  return true;
};
