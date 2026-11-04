import { fileURLToPath } from "node:url";

import type { NextConfig } from "next";

import { readPublicEnv } from "./src/config/env-schema";
import {
  createHeaderRules,
  createInlinedEnv,
  PHASES_REQUIRING_ENV,
} from "./src/config/next-config";

const buildNextConfig = (phase: string): NextConfig => ({
  output: "standalone",
  env: createInlinedEnv(phase),
  reactCompiler: true,
  poweredByHeader: false,
  reactStrictMode: true,
  typedRoutes: true,
  experimental: {
    authInterrupts: true,
  },
  outputFileTracingRoot: fileURLToPath(new URL("../../", import.meta.url)),
  headers() {
    return Promise.resolve(createHeaderRules(phase));
  },
});

export default function createNextConfig(phase: string): NextConfig {
  if (PHASES_REQUIRING_ENV.has(phase)) {
    readPublicEnv();
  }
  return buildNextConfig(phase);
}
