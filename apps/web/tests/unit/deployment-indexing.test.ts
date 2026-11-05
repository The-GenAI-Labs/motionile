import { PHASE_PRODUCTION_BUILD, PHASE_PRODUCTION_SERVER } from "next/constants";
import { afterEach, describe, expect, it, vi } from "vitest";

import { deploymentEnvironment, isIndexableDeployment, releaseVersion } from "@/config/deployment";
import { createHeaderRules, createInlinedEnv } from "@/config/next-config";

vi.mock("@/features/catalog/api/catalog.server.api", () => ({
  catalogPaths: vi.fn().mockResolvedValue({ items: [] }),
}));

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

const SHA = "0123456789abcdef0123456789abcdef01234567";

const headerValues = (rules: ReturnType<typeof createHeaderRules>, key: string) =>
  rules.flatMap((rule) => rule.headers.filter((header) => header.key === key));

const loadSeo = async () => {
  const robots = (await import("@/app/robots")).default;
  const { buildMetadata } = await import("@/lib/seo/metadata");
  return { robots, buildMetadata };
};

describe("deployment", () => {
  it("allows indexing only in production or outside Vercel", () => {
    expect(isIndexableDeployment({ VERCEL_ENV: "production" })).toBe(true);
    expect(isIndexableDeployment({ VERCEL_ENV: undefined })).toBe(true);
    expect(isIndexableDeployment({ VERCEL_ENV: "preview" })).toBe(false);
    expect(isIndexableDeployment({ VERCEL_ENV: "development" })).toBe(false);
  });

  it("names the environment from Vercel, then from the site address", () => {
    expect(
      deploymentEnvironment({ VERCEL_ENV: "preview", NEXT_PUBLIC_SITE_URL: "https://x.com" }),
    ).toBe("preview");
    expect(
      deploymentEnvironment({
        VERCEL_ENV: undefined,
        NEXT_PUBLIC_SITE_URL: "http://localhost:3000",
      }),
    ).toBe("local");
    expect(
      deploymentEnvironment({
        VERCEL_ENV: undefined,
        NEXT_PUBLIC_SITE_URL: "https://motionile.com",
      }),
    ).toBe("self-hosted");
  });

  it("prefers the explicit release version over the commit SHA", () => {
    expect(
      releaseVersion({ NEXT_PUBLIC_RELEASE_VERSION: "web@1.0.0", VERCEL_GIT_COMMIT_SHA: SHA }),
    ).toBe("web@1.0.0");
    expect(
      releaseVersion({ NEXT_PUBLIC_RELEASE_VERSION: undefined, VERCEL_GIT_COMMIT_SHA: SHA }),
    ).toBe(SHA);
    expect(
      releaseVersion({ NEXT_PUBLIC_RELEASE_VERSION: undefined, VERCEL_GIT_COMMIT_SHA: undefined }),
    ).toBeUndefined();
  });
});

describe("next config", () => {
  it("sends X-Robots-Tag on every route of a preview deployment", () => {
    vi.stubEnv("VERCEL_ENV", "preview");

    const rules = createHeaderRules(PHASE_PRODUCTION_SERVER);

    expect(rules[0]?.source).toBe("/:path*");
    expect(headerValues(rules, "X-Robots-Tag")).toEqual([
      { key: "X-Robots-Tag", value: "noindex, nofollow" },
    ]);
  });

  it.each([["production"], [""]])("sends no X-Robots-Tag when VERCEL_ENV is %j", (vercelEnv) => {
    vi.stubEnv("VERCEL_ENV", vercelEnv);

    expect(headerValues(createHeaderRules(PHASE_PRODUCTION_SERVER), "X-Robots-Tag")).toEqual([]);
  });

  it("adds the error tracking and analytics origins to the policy", () => {
    vi.stubEnv("NEXT_PUBLIC_SENTRY_DSN", "https://key@o9.ingest.sentry.io/1");
    vi.stubEnv("NEXT_PUBLIC_ANALYTICS_SRC", "https://stats.motionile.com/script.js");
    vi.stubEnv("NEXT_PUBLIC_ANALYTICS_WEBSITE_ID", "4f8b2c1e-6d3a-4b7f-9e2d-1a5c8f3b7d90");

    const [policy] = headerValues(
      createHeaderRules(PHASE_PRODUCTION_SERVER),
      "Content-Security-Policy",
    );

    expect(policy?.value).toMatch(
      /connect-src [^;]*https:\/\/o9\.ingest\.sentry\.io[^;]*https:\/\/stats\.motionile\.com/,
    );
    expect(policy?.value).toMatch(/script-src [^;]*https:\/\/stats\.motionile\.com/);
  });

  it("inlines the Vercel environment and commit for the browser bundle", () => {
    vi.stubEnv("VERCEL_ENV", "preview");
    vi.stubEnv("VERCEL_GIT_COMMIT_SHA", SHA);

    expect(createInlinedEnv(PHASE_PRODUCTION_BUILD)).toEqual({
      NEXT_PUBLIC_PROVIDERS_MODE: "live",
      VERCEL_ENV: "preview",
      VERCEL_GIT_COMMIT_SHA: SHA,
    });
  });

  it("inlines only the providers mode outside Vercel", () => {
    vi.stubEnv("VERCEL_ENV", "");
    vi.stubEnv("VERCEL_GIT_COMMIT_SHA", "");

    expect(createInlinedEnv(PHASE_PRODUCTION_BUILD)).toEqual({
      NEXT_PUBLIC_PROVIDERS_MODE: "live",
    });
  });
});

describe("robots and metadata", () => {
  it("disallows everything and drops the sitemap outside production", async () => {
    vi.stubEnv("VERCEL_ENV", "preview");

    const { robots, buildMetadata } = await loadSeo();

    expect(robots()).toEqual({ rules: [{ userAgent: "*", disallow: "/" }] });
    expect(buildMetadata({ description: "Pricing", path: "/pricing" }).robots).toEqual({
      index: false,
      follow: false,
    });
  });

  it("allows public pages and lists the sitemap in production", async () => {
    vi.stubEnv("VERCEL_ENV", "production");

    const { robots, buildMetadata } = await loadSeo();
    const result = robots();

    expect(result.sitemap).toBe("https://motionile.test/sitemap.xml");
    expect([result.rules].flat()[0]?.allow).toBe("/");
    expect(buildMetadata({ description: "Pricing", path: "/pricing" }).robots).toEqual({
      index: true,
      follow: true,
    });
    expect(
      buildMetadata({ description: "Private", path: "/private", noIndex: true }).robots,
    ).toEqual({ index: false, follow: false });
  });
});
