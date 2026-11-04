import { describe, expect, it } from "vitest";

import { env } from "@/config/env";
import {
  DEFAULT_API_URL,
  isLoopbackUrl,
  parsePublicEnv,
  parseServerEnv,
  readPublicEnv,
} from "@/config/env-schema";
import { serverEnv } from "@/config/server-env";

describe("public env", () => {
  it("accepts an https site url and strips trailing slashes", () => {
    expect(parsePublicEnv({ NEXT_PUBLIC_SITE_URL: "https://motionile.com/" })).toEqual({
      NEXT_PUBLIC_SITE_URL: "https://motionile.com",
      NEXT_PUBLIC_API_URL: DEFAULT_API_URL,
      NEXT_PUBLIC_PROVIDERS_MODE: "live",
    });
  });

  it("accepts a local http url", () => {
    expect(
      parsePublicEnv({ NEXT_PUBLIC_SITE_URL: "http://localhost:3000" }).NEXT_PUBLIC_SITE_URL,
    ).toBe("http://localhost:3000");
  });

  it("reads the API and CDN urls and treats empty values as unset", () => {
    expect(
      parsePublicEnv({
        NEXT_PUBLIC_SITE_URL: "https://motionile.com",
        NEXT_PUBLIC_API_URL: "https://api.motionile.com/",
        NEXT_PUBLIC_CDN_URL: "https://cdn.motionile.com",
      }),
    ).toEqual({
      NEXT_PUBLIC_SITE_URL: "https://motionile.com",
      NEXT_PUBLIC_API_URL: "https://api.motionile.com",
      NEXT_PUBLIC_CDN_URL: "https://cdn.motionile.com",
      NEXT_PUBLIC_PROVIDERS_MODE: "live",
    });
    expect(
      parsePublicEnv({
        NEXT_PUBLIC_SITE_URL: "https://motionile.com",
        NEXT_PUBLIC_API_URL: "",
        NEXT_PUBLIC_CDN_URL: "",
      }),
    ).toEqual({
      NEXT_PUBLIC_SITE_URL: "https://motionile.com",
      NEXT_PUBLIC_API_URL: DEFAULT_API_URL,
      NEXT_PUBLIC_PROVIDERS_MODE: "live",
    });
  });

  it("rejects a missing site url", () => {
    expect(() => parsePublicEnv({})).toThrow(/NEXT_PUBLIC_SITE_URL/);
  });

  it("rejects non-http urls", () => {
    expect(() => parsePublicEnv({ NEXT_PUBLIC_SITE_URL: "ftp://motionile.com" })).toThrow(
      /Invalid public environment variables/,
    );
    expect(() =>
      parsePublicEnv({
        NEXT_PUBLIC_SITE_URL: "https://motionile.com",
        NEXT_PUBLIC_API_URL: "javascript:alert(1)",
      }),
    ).toThrow(/NEXT_PUBLIC_API_URL/);
  });

  it("exposes the validated environment", () => {
    expect(env.NEXT_PUBLIC_SITE_URL).toBe("https://motionile.test");
    expect(readPublicEnv()).toEqual(env);
  });
});

describe("media origin", () => {
  const withOrigin = (value: string | undefined) =>
    parsePublicEnv({
      NEXT_PUBLIC_SITE_URL: "https://motionile.com",
      NEXT_PUBLIC_MEDIA_ORIGIN: value,
    });

  it("is optional and treats an empty value as unset", () => {
    expect(withOrigin(undefined).NEXT_PUBLIC_MEDIA_ORIGIN).toBeUndefined();
    expect(withOrigin("").NEXT_PUBLIC_MEDIA_ORIGIN).toBeUndefined();
  });

  it("accepts an https origin and a local http origin", () => {
    expect(withOrigin("https://storage.motionile.com/").NEXT_PUBLIC_MEDIA_ORIGIN).toBe(
      "https://storage.motionile.com",
    );
    expect(withOrigin("http://localhost:9000").NEXT_PUBLIC_MEDIA_ORIGIN).toBe(
      "http://localhost:9000",
    );
  });

  it("rejects insecure remote origins, paths and other schemes", () => {
    expect(() => withOrigin("http://storage.motionile.com")).toThrow(/NEXT_PUBLIC_MEDIA_ORIGIN/);
    expect(() => withOrigin("https://storage.motionile.com/bucket")).toThrow(
      /NEXT_PUBLIC_MEDIA_ORIGIN/,
    );
    expect(() => withOrigin("https://storage.motionile.com/?a=1")).toThrow(
      /NEXT_PUBLIC_MEDIA_ORIGIN/,
    );
    expect(() => withOrigin("ftp://storage.motionile.com")).toThrow(/NEXT_PUBLIC_MEDIA_ORIGIN/);
    expect(() => withOrigin("*")).toThrow(/NEXT_PUBLIC_MEDIA_ORIGIN/);
  });
});

describe("providers mode", () => {
  const withMode = (siteUrl: string, mode: string | undefined) =>
    parsePublicEnv({ NEXT_PUBLIC_SITE_URL: siteUrl, NEXT_PUBLIC_PROVIDERS_MODE: mode });

  it("defaults to live providers and treats an empty value as unset", () => {
    expect(withMode("https://motionile.com", undefined).NEXT_PUBLIC_PROVIDERS_MODE).toBe("live");
    expect(withMode("https://motionile.com", "").NEXT_PUBLIC_PROVIDERS_MODE).toBe("live");
    expect(withMode("https://motionile.com", "live").NEXT_PUBLIC_PROVIDERS_MODE).toBe("live");
  });

  it.each([
    "http://localhost:3000",
    "https://localhost:3443",
    "http://127.0.0.1:3000",
    "http://app.localhost:3000",
  ])("allows fake providers on the local site %s", (siteUrl) => {
    expect(withMode(siteUrl, "fake").NEXT_PUBLIC_PROVIDERS_MODE).toBe("fake");
  });

  it.each([
    "https://motionile.com",
    "https://staging.motionile.dev",
    "https://localhost.evil.example",
    "https://motionile.com/localhost",
  ])("rejects fake providers for the deployed site %s", (siteUrl) => {
    expect(() => withMode(siteUrl, "fake")).toThrow(/NEXT_PUBLIC_PROVIDERS_MODE/);
  });

  it("rejects unknown modes", () => {
    expect(() => withMode("http://localhost:3000", "sandbox")).toThrow(
      /NEXT_PUBLIC_PROVIDERS_MODE/,
    );
  });

  it("reports whether a url is a loopback address", () => {
    expect(isLoopbackUrl("http://localhost:3000")).toBe(true);
    expect(isLoopbackUrl("https://motionile.com")).toBe(false);
    expect(isLoopbackUrl("not a url")).toBe(false);
  });

  it("exposes the validated mode", () => {
    expect(env.NEXT_PUBLIC_PROVIDERS_MODE).toBe("live");
  });
});

describe("error tracking and analytics", () => {
  const site = { NEXT_PUBLIC_SITE_URL: "https://motionile.com" };
  const dsn = "https://publickey@o123.ingest.sentry.io/456";
  const analytics = {
    NEXT_PUBLIC_ANALYTICS_SRC: "https://stats.motionile.com/script.js",
    NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: "4f8b2c1e-6d3a-4b7f-9e2d-1a5c8f3b7d90",
  };

  it("leaves every optional value unset by default and treats empty values as unset", () => {
    const parsed = parsePublicEnv({
      ...site,
      NEXT_PUBLIC_SENTRY_DSN: "",
      NEXT_PUBLIC_ANALYTICS_SRC: "",
      NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: "",
      NEXT_PUBLIC_RELEASE_VERSION: "",
      VERCEL_ENV: "",
      VERCEL_GIT_COMMIT_SHA: "",
    });

    expect(parsed.NEXT_PUBLIC_SENTRY_DSN).toBeUndefined();
    expect(parsed.NEXT_PUBLIC_ANALYTICS_SRC).toBeUndefined();
    expect(parsed.NEXT_PUBLIC_ANALYTICS_WEBSITE_ID).toBeUndefined();
    expect(parsed.NEXT_PUBLIC_RELEASE_VERSION).toBeUndefined();
    expect(parsed.VERCEL_ENV).toBeUndefined();
    expect(parsed.VERCEL_GIT_COMMIT_SHA).toBeUndefined();
  });

  it("accepts an https DSN with a public key", () => {
    expect(parsePublicEnv({ ...site, NEXT_PUBLIC_SENTRY_DSN: dsn }).NEXT_PUBLIC_SENTRY_DSN).toBe(
      dsn,
    );
  });

  it.each([
    "http://publickey@o123.ingest.sentry.io/456",
    "https://o123.ingest.sentry.io/456",
    "https://publickey:secret@o123.ingest.sentry.io/456",
    "https://publickey@o123.ingest.sentry.io/456?x=1",
    "not a dsn",
  ])("rejects the DSN %s", (value) => {
    expect(() => parsePublicEnv({ ...site, NEXT_PUBLIC_SENTRY_DSN: value })).toThrow(
      /NEXT_PUBLIC_SENTRY_DSN/,
    );
  });

  it("accepts the analytics script and website id together", () => {
    const parsed = parsePublicEnv({ ...site, ...analytics });

    expect(parsed.NEXT_PUBLIC_ANALYTICS_SRC).toBe(analytics.NEXT_PUBLIC_ANALYTICS_SRC);
    expect(parsed.NEXT_PUBLIC_ANALYTICS_WEBSITE_ID).toBe(
      analytics.NEXT_PUBLIC_ANALYTICS_WEBSITE_ID,
    );
  });

  it("requires the analytics script and website id to be set together", () => {
    expect(() =>
      parsePublicEnv({ ...site, NEXT_PUBLIC_ANALYTICS_SRC: analytics.NEXT_PUBLIC_ANALYTICS_SRC }),
    ).toThrow(/NEXT_PUBLIC_ANALYTICS_WEBSITE_ID/);
    expect(() =>
      parsePublicEnv({
        ...site,
        NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: analytics.NEXT_PUBLIC_ANALYTICS_WEBSITE_ID,
      }),
    ).toThrow(/NEXT_PUBLIC_ANALYTICS_SRC/);
  });

  it.each([
    { NEXT_PUBLIC_ANALYTICS_SRC: "http://stats.motionile.com/script.js" },
    { NEXT_PUBLIC_ANALYTICS_SRC: "https://user:pass@stats.motionile.com/script.js" },
    { NEXT_PUBLIC_ANALYTICS_SRC: "javascript:alert(1)" },
    { NEXT_PUBLIC_ANALYTICS_WEBSITE_ID: "not-a-uuid" },
  ])("rejects invalid analytics settings %o", (override) => {
    expect(() => parsePublicEnv({ ...site, ...analytics, ...override })).toThrow(
      /NEXT_PUBLIC_ANALYTICS_(SRC|WEBSITE_ID)/,
    );
  });

  it("accepts a bounded release version and rejects anything else", () => {
    expect(
      parsePublicEnv({ ...site, NEXT_PUBLIC_RELEASE_VERSION: "web@1.4.0+build.7" })
        .NEXT_PUBLIC_RELEASE_VERSION,
    ).toBe("web@1.4.0+build.7");
    for (const value of ["a".repeat(201), "-leading", "has space", "line\nbreak", "a/b"]) {
      expect(() => parsePublicEnv({ ...site, NEXT_PUBLIC_RELEASE_VERSION: value })).toThrow(
        /NEXT_PUBLIC_RELEASE_VERSION/,
      );
    }
  });

  it("accepts the Vercel environment names and commit SHA", () => {
    const sha = "0123456789abcdef0123456789abcdef01234567";
    for (const name of ["production", "preview", "development"]) {
      expect(parsePublicEnv({ ...site, VERCEL_ENV: name }).VERCEL_ENV).toBe(name);
    }
    expect(parsePublicEnv({ ...site, VERCEL_GIT_COMMIT_SHA: sha }).VERCEL_GIT_COMMIT_SHA).toBe(sha);
    expect(() => parsePublicEnv({ ...site, VERCEL_ENV: "staging" })).toThrow(/VERCEL_ENV/);
    expect(() => parsePublicEnv({ ...site, VERCEL_GIT_COMMIT_SHA: "main" })).toThrow(
      /VERCEL_GIT_COMMIT_SHA/,
    );
  });
});

describe("server env", () => {
  it("prefers the internal API url", () => {
    expect(parseServerEnv({ API_INTERNAL_URL: "http://api:8000/" }, env)).toEqual({
      apiBaseUrl: "http://api:8000",
    });
  });

  it("falls back to the public API url", () => {
    expect(parseServerEnv({ API_INTERNAL_URL: "" }, env)).toEqual({
      apiBaseUrl: env.NEXT_PUBLIC_API_URL,
    });
    expect(serverEnv.apiBaseUrl).toBe(DEFAULT_API_URL);
  });

  it("rejects an invalid internal url", () => {
    expect(() => parseServerEnv({ API_INTERNAL_URL: "not a url" }, env)).toThrow(
      /Invalid server environment variables/,
    );
  });
});
