import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { allowsStockPreviews } from "@/config/nonce-csp";
import {
  buildCspDirectives,
  buildHeaderRules,
  STOCK_PREVIEW_ORIGINS,
} from "@/config/security-headers";
import { proxy } from "@/proxy";

const production = {
  isDevelopment: false,
  siteUrl: "https://motionile.com",
  apiUrl: "https://api.motionile.com",
  cdnUrl: "https://cdn.motionile.com",
};

const JOB_PATH = "/jobs/0197c5a2-1b2c-7d3e-8f40-5a6b7c8da001";

const signedIn = (path: string): NextRequest =>
  new NextRequest(`https://motionile.test${path}`, { headers: { cookie: "__Secure-mo_auth=1" } });

const imageSources = (policy: string | null): string[] =>
  policy
    ?.split("; ")
    .find((directive) => directive.startsWith("img-src "))
    ?.split(" ")
    .slice(1) ?? [];

describe("stock preview images", () => {
  it("adds only the two provider preview hosts, and only when asked", () => {
    expect(STOCK_PREVIEW_ORIGINS).toEqual(["https://cdn.pixabay.com", "https://images.pexels.com"]);
    expect(buildCspDirectives(production)["img-src"]).toEqual([
      "'self'",
      "data:",
      "https://cdn.motionile.com",
    ]);
    const allowed = buildCspDirectives({ ...production, stockPreviews: true });
    expect(allowed["img-src"]).toEqual([
      "'self'",
      "data:",
      "https://cdn.motionile.com",
      ...STOCK_PREVIEW_ORIGINS,
    ]);
    const { "img-src": withPreviews, ...otherWith } = allowed;
    const { "img-src": withoutPreviews, ...otherWithout } = buildCspDirectives(production);
    expect(withPreviews).not.toEqual(withoutPreviews);
    expect(otherWith).toEqual(otherWithout);
  });

  it("allows them on the job page that hosts the storyboard editor and nowhere else", () => {
    expect(allowsStockPreviews(JOB_PATH)).toBe(true);
    expect(allowsStockPreviews(`${JOB_PATH}/media`)).toBe(false);
    expect(allowsStockPreviews("/jobs")).toBe(false);
    expect(allowsStockPreviews("/create")).toBe(false);
    expect(allowsStockPreviews("/brand")).toBe(false);
  });

  it("sends the hosts in the job page policy only", () => {
    const jobPolicy = proxy(signedIn(JOB_PATH)).headers.get("Content-Security-Policy");
    expect(imageSources(jobPolicy)).toEqual(expect.arrayContaining([...STOCK_PREVIEW_ORIGINS]));
    for (const path of ["/create", "/library", "/brand", "/dashboard", `${JOB_PATH}/x`]) {
      const policy = proxy(signedIn(path)).headers.get("Content-Security-Policy");
      for (const origin of STOCK_PREVIEW_ORIGINS) {
        expect(policy ?? "").not.toContain(origin);
      }
    }
  });

  it("never adds them to the static policy", () => {
    const serialized = JSON.stringify(buildHeaderRules(production));
    for (const origin of STOCK_PREVIEW_ORIGINS) {
      expect(serialized).not.toContain(origin);
    }
  });
});
