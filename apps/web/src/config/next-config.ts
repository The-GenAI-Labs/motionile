import { PHASE_DEVELOPMENT_SERVER, PHASE_PRODUCTION_BUILD } from "next/constants";

import { readPublicEnv } from "./env-schema";
import { securityHeaderOptionsFrom } from "./security-header-options";
import { buildHeaderRules, type HeaderRule } from "./security-headers";

export const PHASES_REQUIRING_ENV: ReadonlySet<string> = new Set([
  PHASE_DEVELOPMENT_SERVER,
  PHASE_PRODUCTION_BUILD,
]);

export const createHeaderRules = (phase: string): HeaderRule[] =>
  buildHeaderRules(securityHeaderOptionsFrom(readPublicEnv(), phase === PHASE_DEVELOPMENT_SERVER));

const definedEntries = (values: Record<string, string | undefined>): Record<string, string> =>
  Object.fromEntries(
    Object.entries(values).filter((entry): entry is [string, string] => entry[1] !== undefined),
  );

export const createInlinedEnv = (phase: string): Record<string, string> => {
  if (!PHASES_REQUIRING_ENV.has(phase)) {
    return {};
  }
  const publicEnv = readPublicEnv();
  return definedEntries({
    NEXT_PUBLIC_PROVIDERS_MODE: publicEnv.NEXT_PUBLIC_PROVIDERS_MODE,
    VERCEL_ENV: publicEnv.VERCEL_ENV,
    VERCEL_GIT_COMMIT_SHA: publicEnv.VERCEL_GIT_COMMIT_SHA,
  });
};
