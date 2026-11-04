import { z } from "zod";

export const DEFAULT_API_URL = "http://localhost:8000";

export const PROVIDERS_MODES = ["fake", "live"] as const;

export type ProvidersMode = (typeof PROVIDERS_MODES)[number];

const LOOPBACK_HOSTNAMES = new Set(["localhost", "127.0.0.1", "[::1]"]);

const stripTrailingSlashes = (value: string): string => value.replace(/\/+$/, "");

const emptyToUndefined = (value: unknown): unknown => (value === "" ? undefined : value);

export const httpUrlSchema = z.url({ protocol: /^https?$/ }).transform(stripTrailingSlashes);

export const isLoopbackUrl = (url: string): boolean => {
  if (!URL.canParse(url)) {
    return false;
  }
  const hostname = new URL(url).hostname;
  return LOOPBACK_HOSTNAMES.has(hostname) || hostname.endsWith(".localhost");
};

const isOriginOnly = (value: string): boolean => new URL(value).origin === value;

const isSecureOrLoopback = (value: string): boolean =>
  new URL(value).protocol === "https:" || isLoopbackUrl(value);

export const mediaOriginSchema = httpUrlSchema
  .refine(isOriginOnly, "must be an origin without a path, query or fragment")
  .refine(isSecureOrLoopback, "must use https unless it is a local address");

export const VERCEL_ENVIRONMENTS = ["production", "preview", "development"] as const;

export type VercelEnvironment = (typeof VERCEL_ENVIRONMENTS)[number];

const MAX_URL_LENGTH = 2048;

const satisfiesWhenParsable =
  (condition: (url: URL) => boolean) =>
  (value: string): boolean =>
    !URL.canParse(value) || condition(new URL(value));

const hasNoQueryOrFragment = satisfiesWhenParsable((url) => url.search === "" && url.hash === "");

const hasNoPassword = satisfiesWhenParsable((url) => url.password === "");

const hasPublicKey = satisfiesWhenParsable((url) => url.username !== "");

const hasNoCredentials = satisfiesWhenParsable((url) => url.username === "" && url.password === "");

export const httpsUrlSchema = z
  .url({ protocol: /^https$/ })
  .max(MAX_URL_LENGTH)
  .refine(hasNoQueryOrFragment, "must not contain a query or fragment");

export const sentryDsnSchema = httpsUrlSchema
  .refine(hasPublicKey, "must contain the public key before the host")
  .refine(hasNoPassword, "must not contain a secret key");

export const analyticsScriptSchema = httpsUrlSchema.refine(
  hasNoCredentials,
  "must not contain credentials",
);

export const mcpServerUrlSchema = httpsUrlSchema.refine(
  hasNoCredentials,
  "must not contain credentials",
);

export const releaseVersionSchema = z
  .string()
  .regex(
    /^[A-Za-z0-9][A-Za-z0-9._+@-]{0,199}$/,
    "must be 1 to 200 letters, digits or . _ + @ - and start with a letter or digit",
  );

export const commitShaSchema = z.string().regex(/^[0-9a-f]{40}$/, "must be a full git commit SHA");

export const siteVerificationSchema = z
  .string()
  .regex(/^[A-Za-z0-9_-]{10,100}$/, "must be the content value of the verification meta tag");

export const publicEnvSchema = z
  .object({
    NEXT_PUBLIC_SITE_URL: httpUrlSchema,
    NEXT_PUBLIC_API_URL: z.preprocess(emptyToUndefined, httpUrlSchema.default(DEFAULT_API_URL)),
    NEXT_PUBLIC_TURNSTILE_SITE_KEY: z.preprocess(emptyToUndefined, z.string().min(1).optional()),
    NEXT_PUBLIC_JWKS_URL: z.preprocess(emptyToUndefined, httpUrlSchema.optional()),
    NEXT_PUBLIC_CDN_URL: z.preprocess(emptyToUndefined, httpUrlSchema.optional()),
    NEXT_PUBLIC_MEDIA_ORIGIN: z.preprocess(emptyToUndefined, mediaOriginSchema.optional()),
    NEXT_PUBLIC_PROVIDERS_MODE: z.preprocess(
      emptyToUndefined,
      z.enum(PROVIDERS_MODES).default("live"),
    ),
    NEXT_PUBLIC_SENTRY_DSN: z.preprocess(emptyToUndefined, sentryDsnSchema.optional()),
    NEXT_PUBLIC_ANALYTICS_SRC: z.preprocess(emptyToUndefined, analyticsScriptSchema.optional()),
    NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: z.preprocess(emptyToUndefined, z.uuid().optional()),
    NEXT_PUBLIC_RELEASE_VERSION: z.preprocess(emptyToUndefined, releaseVersionSchema.optional()),
    NEXT_PUBLIC_MCP_URL: z.preprocess(emptyToUndefined, mcpServerUrlSchema.optional()),
    NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION: z.preprocess(
      emptyToUndefined,
      siteVerificationSchema.optional(),
    ),
    VERCEL_ENV: z.preprocess(emptyToUndefined, z.enum(VERCEL_ENVIRONMENTS).optional()),
    VERCEL_GIT_COMMIT_SHA: z.preprocess(emptyToUndefined, commitShaSchema.optional()),
  })
  .check((context) => {
    const { NEXT_PUBLIC_SITE_URL: siteUrl, NEXT_PUBLIC_PROVIDERS_MODE: mode } = context.value;
    if (mode === "fake" && !isLoopbackUrl(siteUrl)) {
      context.issues.push({
        code: "custom",
        message: "fake providers are only allowed when NEXT_PUBLIC_SITE_URL is a local address",
        path: ["NEXT_PUBLIC_PROVIDERS_MODE"],
        input: mode,
      });
    }
  })
  .check((context) => {
    const { NEXT_PUBLIC_ANALYTICS_SRC: src, NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: websiteId } =
      context.value;
    if (src !== undefined && websiteId === undefined) {
      context.issues.push({
        code: "custom",
        message: "must be set together with NEXT_PUBLIC_ANALYTICS_SRC",
        path: ["NEXT_PUBLIC_ANALYTICS_WEBSITE_ID"],
        input: websiteId,
      });
    }
    if (src === undefined && websiteId !== undefined) {
      context.issues.push({
        code: "custom",
        message: "must be set together with NEXT_PUBLIC_ANALYTICS_WEBSITE_ID",
        path: ["NEXT_PUBLIC_ANALYTICS_SRC"],
        input: src,
      });
    }
  });

export type PublicEnv = z.infer<typeof publicEnvSchema>;

export const parsePublicEnv = (source: Record<string, string | undefined>): PublicEnv => {
  const result = publicEnvSchema.safeParse(source);
  if (!result.success) {
    throw new Error(`Invalid public environment variables:\n${z.prettifyError(result.error)}`);
  }
  return result.data;
};

export const readPublicEnv = (): PublicEnv =>
  parsePublicEnv({
    NEXT_PUBLIC_SITE_URL: process.env.NEXT_PUBLIC_SITE_URL,
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL,
    NEXT_PUBLIC_CDN_URL: process.env.NEXT_PUBLIC_CDN_URL,
    NEXT_PUBLIC_MEDIA_ORIGIN: process.env.NEXT_PUBLIC_MEDIA_ORIGIN,
    NEXT_PUBLIC_TURNSTILE_SITE_KEY: process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY,
    NEXT_PUBLIC_JWKS_URL: process.env.NEXT_PUBLIC_JWKS_URL,
    NEXT_PUBLIC_PROVIDERS_MODE: process.env.NEXT_PUBLIC_PROVIDERS_MODE,
    NEXT_PUBLIC_SENTRY_DSN: process.env.NEXT_PUBLIC_SENTRY_DSN,
    NEXT_PUBLIC_ANALYTICS_SRC: process.env.NEXT_PUBLIC_ANALYTICS_SRC,
    NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: process.env.NEXT_PUBLIC_ANALYTICS_WEBSITE_ID,
    NEXT_PUBLIC_RELEASE_VERSION: process.env.NEXT_PUBLIC_RELEASE_VERSION,
    NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION: process.env.NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION,
    NEXT_PUBLIC_MCP_URL: process.env.NEXT_PUBLIC_MCP_URL,
    VERCEL_ENV: process.env.VERCEL_ENV,
    VERCEL_GIT_COMMIT_SHA: process.env.VERCEL_GIT_COMMIT_SHA,
  });

export const serverEnvSchema = z.object({
  API_INTERNAL_URL: z.preprocess(emptyToUndefined, httpUrlSchema.optional()),
  CATALOG_REVALIDATION_SECRET: z.preprocess(emptyToUndefined, z.string().min(32).optional()),
});

export interface ServerEnv {
  apiBaseUrl: string;
  catalogRevalidationSecret?: string;
}

export const parseServerEnv = (
  source: Record<string, string | undefined>,
  publicEnv: PublicEnv,
): ServerEnv => {
  const result = serverEnvSchema.safeParse(source);
  if (!result.success) {
    throw new Error(`Invalid server environment variables:\n${z.prettifyError(result.error)}`);
  }
  return {
    apiBaseUrl: result.data.API_INTERNAL_URL ?? publicEnv.NEXT_PUBLIC_API_URL,
    ...(result.data.CATALOG_REVALIDATION_SECRET === undefined
      ? {}
      : { catalogRevalidationSecret: result.data.CATALOG_REVALIDATION_SECRET }),
  };
};
