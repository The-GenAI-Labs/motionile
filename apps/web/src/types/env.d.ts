declare namespace NodeJS {
  interface ProcessEnv {
    readonly NEXT_PUBLIC_SITE_URL?: string;
    readonly NEXT_PUBLIC_API_URL?: string;
    readonly NEXT_PUBLIC_CDN_URL?: string;
    readonly NEXT_PUBLIC_MEDIA_ORIGIN?: string;
    readonly NEXT_PUBLIC_TURNSTILE_SITE_KEY?: string;
    readonly NEXT_PUBLIC_JWKS_URL?: string;
    readonly NEXT_PUBLIC_PROVIDERS_MODE?: string;
    readonly NEXT_PUBLIC_SENTRY_DSN?: string;
    readonly NEXT_PUBLIC_ANALYTICS_SRC?: string;
    readonly NEXT_PUBLIC_ANALYTICS_WEBSITE_ID?: string;
    readonly NEXT_PUBLIC_RELEASE_VERSION?: string;
    readonly NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION?: string;
    readonly NEXT_PUBLIC_MCP_URL?: string;
    readonly VERCEL_ENV?: string;
    readonly VERCEL_GIT_COMMIT_SHA?: string;
    readonly NEXT_RUNTIME?: string;
    readonly AUTH_JWT_ISSUER?: string;
    readonly AUTH_JWT_AUDIENCE?: string;
    readonly CATALOG_REVALIDATION_SECRET?: string;
    readonly API_INTERNAL_URL?: string;
    readonly SHARE_INTERNAL_SECRET?: string;
  }
}
