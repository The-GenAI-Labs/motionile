import { afterEach, describe, expect, it, vi } from "vitest";

import {
  buildBreadcrumbListJsonLd,
  buildFaqPageJsonLd,
  buildOrganizationJsonLd,
  buildProductJsonLd,
  buildSoftwareApplicationJsonLd,
  buildVideoObjectJsonLd,
  buildWebSiteJsonLd,
  type JsonLdDocument,
  serializeJsonLd,
} from "@/lib/seo/json-ld";
import { buildSiteVerification } from "@/lib/seo/verification";

vi.mock("@/features/catalog/api/catalog.server.api", () => ({
  catalogPaths: vi.fn().mockResolvedValue({
    items: [
      { path: "/explore", lastModified: "2026-10-01T00:00:00Z" },
      { path: "/explore/education", lastModified: "2026-10-01T00:00:00Z" },
      { path: "/explore/education/mathematics", lastModified: "2026-10-02T00:00:00Z" },
      {
        path: "/explore/education/mathematics/linear-equations",
        lastModified: "2026-10-03T00:00:00Z",
      },
    ],
  }),
}));

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

type Node = Record<string, unknown>;

const ISO_DATE_TIME = /^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2}))?$/;
const ISO_DURATION = /^PT(\d+H)?(\d+M)?(\d+S)?$/;
const DECIMAL_PRICE = /^\d+(\.\d{1,2})?$/;
const CURRENCY = /^[A-Z]{3}$/;

const isText = (value: unknown): value is string =>
  typeof value === "string" && value.trim().length > 0;

const isAbsoluteUrl = (value: unknown): boolean =>
  typeof value === "string" && /^https?:\/\//.test(value) && URL.canParse(value);

const asNode = (value: unknown): Node =>
  typeof value === "object" && value !== null ? (value as Node) : {};

const offerProblems = (offer: unknown, path: string): string[] => {
  const node = asNode(offer);
  const problems: string[] = [];
  if (node["@type"] !== "Offer") problems.push(`${path}.@type must be Offer`);
  if (typeof node["price"] !== "string" || !DECIMAL_PRICE.test(node["price"])) {
    problems.push(`${path}.price must be a decimal string`);
  }
  if (typeof node["priceCurrency"] !== "string" || !CURRENCY.test(node["priceCurrency"])) {
    problems.push(`${path}.priceCurrency must be an ISO 4217 code`);
  }
  return problems;
};

const typeRules: Record<string, (node: Node) => string[]> = {
  Organization: (node) => [
    ...(isText(node["name"]) ? [] : ["name is required"]),
    ...(isAbsoluteUrl(node["url"]) ? [] : ["url must be absolute"]),
    ...(isAbsoluteUrl(node["logo"]) ? [] : ["logo must be absolute"]),
  ],
  WebSite: (node) => [
    ...(isText(node["name"]) ? [] : ["name is required"]),
    ...(isAbsoluteUrl(node["url"]) ? [] : ["url must be absolute"]),
  ],
  SoftwareApplication: (node) => [
    ...(isText(node["name"]) ? [] : ["name is required"]),
    ...(isText(node["applicationCategory"]) ? [] : ["applicationCategory is required"]),
    ...(isText(node["operatingSystem"]) ? [] : ["operatingSystem is required"]),
    ...offerProblems(node["offers"], "offers"),
  ],
  BreadcrumbList: (node) => {
    const items = Array.isArray(node["itemListElement"]) ? node["itemListElement"] : [];
    if (items.length === 0) return ["itemListElement must not be empty"];
    return items.flatMap((item: unknown, index) => {
      const entry = asNode(item);
      return [
        ...(entry["@type"] === "ListItem" ? [] : [`item ${index} must be a ListItem`]),
        ...(entry["position"] === index + 1
          ? []
          : [`item ${index} must have position ${index + 1}`]),
        ...(isText(entry["name"]) ? [] : [`item ${index} needs a name`]),
        ...(isAbsoluteUrl(entry["item"]) ? [] : [`item ${index} needs an absolute item url`]),
      ];
    });
  },
  VideoObject: (node) => {
    const thumbnails = Array.isArray(node["thumbnailUrl"]) ? node["thumbnailUrl"] : [];
    return [
      ...(isText(node["name"]) ? [] : ["name is required"]),
      ...(isText(node["description"]) ? [] : ["description is required"]),
      ...(thumbnails.length > 0 && thumbnails.every(isAbsoluteUrl)
        ? []
        : ["thumbnailUrl needs at least one absolute url"]),
      ...(typeof node["uploadDate"] === "string" && ISO_DATE_TIME.test(node["uploadDate"])
        ? []
        : ["uploadDate must be an ISO 8601 date"]),
      ...(node["duration"] === undefined ||
      (typeof node["duration"] === "string" && ISO_DURATION.test(node["duration"]))
        ? []
        : ["duration must be an ISO 8601 duration"]),
      ...(node["contentUrl"] === undefined || isAbsoluteUrl(node["contentUrl"])
        ? []
        : ["contentUrl must be absolute"]),
    ];
  },
  Product: (node) => [
    ...(isText(node["name"]) ? [] : ["name is required"]),
    ...offerProblems(node["offers"], "offers"),
  ],
  FAQPage: (node) => {
    const questions = Array.isArray(node["mainEntity"]) ? node["mainEntity"] : [];
    if (questions.length === 0) return ["mainEntity must not be empty"];
    return questions.flatMap((question: unknown, index) => {
      const entry = asNode(question);
      const answer = asNode(entry["acceptedAnswer"]);
      return [
        ...(entry["@type"] === "Question" ? [] : [`question ${index} must be a Question`]),
        ...(isText(entry["name"]) ? [] : [`question ${index} needs its text`]),
        ...(answer["@type"] === "Answer" && isText(answer["text"])
          ? []
          : [`question ${index} needs an Answer with text`]),
      ];
    });
  },
};

const structuredDataProblems = (document: JsonLdDocument): string[] => {
  const parsed = asNode(JSON.parse(serializeJsonLd(document)));
  const type = parsed["@type"];
  if (parsed["@context"] !== "https://schema.org") return ["@context must be https://schema.org"];
  if (typeof type !== "string" || !(type in typeRules)) return [`unknown @type ${String(type)}`];
  return typeRules[type]?.(parsed) ?? [];
};

const video = buildVideoObjectJsonLd({
  name: "How DNS works",
  description: "DNS explained in one minute",
  path: "/v/abcdefghij",
  thumbnailUrls: ["/opengraph-image"],
  uploadDate: "2026-10-01T10:00:00.000Z",
  durationSeconds: 61,
  contentUrl: "https://cdn.motionile.test/media/u/1/video.mp4",
  embedUrl: "/v/abcdefghij",
});

describe("structured data for every page type", () => {
  it.each<[string, JsonLdDocument]>([
    ["the home page organization", buildOrganizationJsonLd()],
    ["the home page website", buildWebSiteJsonLd()],
    ["the home page software application", buildSoftwareApplicationJsonLd()],
    [
      "catalog breadcrumbs",
      buildBreadcrumbListJsonLd([
        { name: "Explore", path: "/explore" },
        { name: "Education", path: "/explore/education" },
        { name: "Mathematics", path: "/explore/education/mathematics" },
      ]),
    ],
    ["a shared video", video],
    [
      "a pricing product",
      buildProductJsonLd({
        code: "pack_creator",
        name: "Creator pack",
        description: null,
        pricePaise: 49900,
        currency: "INR",
        path: "/pricing",
      }),
    ],
    [
      "a frequently asked questions page",
      buildFaqPageJsonLd([
        { question: "Does connecting cost credits?", answer: "No, only creating videos does." },
        { question: "Can I revoke access?", answer: "Yes, from your integration settings." },
      ]),
    ],
  ])("%s has every required property", (_label, document) => {
    expect(structuredDataProblems(document)).toEqual([]);
  });

  it("flags a video without an upload date or thumbnails", () => {
    const undated = buildVideoObjectJsonLd({
      name: "How DNS works",
      description: "DNS explained in one minute",
      path: "/v/abcdefghij",
      thumbnailUrls: [],
    });
    expect(structuredDataProblems(undated)).toEqual([
      "thumbnailUrl needs at least one absolute url",
      "uploadDate must be an ISO 8601 date",
    ]);
  });

  it("flags breadcrumbs that do not count from one", () => {
    const breadcrumbs = buildBreadcrumbListJsonLd([{ name: "Explore", path: "/explore" }]);
    const shifted = {
      ...breadcrumbs,
      itemListElement: breadcrumbs.itemListElement.map((item) => ({ ...item, position: 2 })),
    };
    expect(structuredDataProblems(shifted)).toEqual(["item 0 must have position 1"]);
  });

  it("offers the software application with a decimal price in rupees", () => {
    expect(buildSoftwareApplicationJsonLd().offers).toMatchObject({
      "@type": "Offer",
      price: "0",
      priceCurrency: "INR",
    });
  });
});

describe("Search Console verification", () => {
  it("renders the google verification token only when it is configured", () => {
    expect(buildSiteVerification({ NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION: undefined })).toEqual({});
    expect(
      buildSiteVerification({ NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION: "abcDEF123_-xyz" }),
    ).toEqual({ verification: { google: "abcDEF123_-xyz" } });
  });

  it("adds the token to the root metadata from the environment", async () => {
    vi.stubEnv("NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION", "search-console-token-123");
    const { metadata } = await import("@/app/layout");

    expect(metadata.verification).toEqual({ google: "search-console-token-123" });
  });

  it("leaves the root metadata without verification by default", async () => {
    const { metadata } = await import("@/app/layout");

    expect(metadata.verification).toBeUndefined();
  });

  it("rejects a pasted meta tag instead of its content value", async () => {
    const { parsePublicEnv } = await import("@/config/env-schema");

    expect(() =>
      parsePublicEnv({
        NEXT_PUBLIC_SITE_URL: "https://motionile.test",
        NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION: '<meta name="google-site-verification" content="x">',
      }),
    ).toThrow(/NEXT_PUBLIC_GOOGLE_SITE_VERIFICATION/);
  });
});

describe("production sitemap and robots", () => {
  it("lists only crawlable absolute urls, including every catalog depth", async () => {
    vi.stubEnv("VERCEL_ENV", "production");
    const sitemap = (await import("@/app/sitemap")).default;
    const robots = (await import("@/app/robots")).default;
    const entries = await sitemap();
    const rules = [robots().rules].flat();
    const disallowed = rules.flatMap((rule) => [rule.disallow ?? []].flat());

    expect(entries.map((entry) => new URL(entry.url).pathname)).toEqual(
      expect.arrayContaining([
        "/",
        "/pricing",
        "/explore/education",
        "/explore/education/mathematics",
        "/explore/education/mathematics/linear-equations",
      ]),
    );
    for (const entry of entries) {
      expect(isAbsoluteUrl(entry.url)).toBe(true);
      const path = new URL(entry.url).pathname;
      expect(disallowed.some((prefix) => prefix !== "" && path.startsWith(prefix))).toBe(false);
    }
    expect(robots().sitemap).toBe("https://motionile.test/sitemap.xml");
  });

  it("disallows the whole site and drops the sitemap on a preview deployment", async () => {
    vi.stubEnv("VERCEL_ENV", "preview");
    const robots = (await import("@/app/robots")).default;
    const result = robots();

    expect([result.rules].flat()).toEqual([{ userAgent: "*", disallow: "/" }]);
    expect(result.sitemap).toBeUndefined();
  });
});
