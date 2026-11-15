import { readdirSync } from "node:fs";
import { join } from "node:path";

import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import {
  CONTENT_SECURITY_POLICY_HEADER,
  createCspNonce,
  NONCE_CSP_ROUTE_PREFIXES,
  nonceContentSecurityPolicy,
  usesNonceCsp,
} from "@/config/nonce-csp";
import { buildCspDirectives, inlineScriptSource } from "@/config/security-headers";
import { config, proxy } from "@/proxy";

const production = {
  isDevelopment: false,
  siteUrl: "https://motionile.com",
  apiUrl: "https://api.motionile.com",
  cdnUrl: "https://cdn.motionile.com",
  analyticsScriptUrl: "https://stats.motionile.com/script.js",
};

const nonce = "AAECAwQFBgcICQoLDA0ODw==";

const scriptSources = (policy: string): string[] =>
  policy
    .split("; ")
    .find((directive) => directive.startsWith("script-src "))
    ?.split(" ")
    .slice(1) ?? [];

const signedInRequest = (path: string): NextRequest =>
  new NextRequest(`https://motionile.test${path}`, { headers: { cookie: "__Secure-mo_auth=1" } });

const segmentsOf = (group: string): string[] =>
  readdirSync(join(process.cwd(), "src", "app", group), { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => `/${entry.name}`);

describe("nonce content security policy", () => {
  it("replaces unsafe-inline with the nonce and keeps every reviewed script origin", () => {
    const staticSources = buildCspDirectives(production)["script-src"];
    const nonceSources = scriptSources(nonceContentSecurityPolicy(production, nonce));

    expect(nonceSources).toEqual([
      "'self'",
      `'nonce-${nonce}'`,
      "https://challenges.cloudflare.com",
      "https://checkout.razorpay.com",
      "https://stats.motionile.com",
    ]);
    expect(nonceSources).not.toContain("'unsafe-inline'");
    expect(nonceSources).not.toContain("'strict-dynamic'");
    expect(nonceSources).not.toContain("'unsafe-eval'");
    expect(staticSources?.filter((source) => source !== "'unsafe-inline'")).toEqual(
      nonceSources.filter((source) => source !== `'nonce-${nonce}'`),
    );
  });

  it("keeps every other directive identical to the static policy", () => {
    const withNonce = buildCspDirectives({ ...production, scriptNonce: nonce });
    const withoutNonce = buildCspDirectives(production);
    const { "script-src": nonceScripts, ...nonceRest } = withNonce;
    const { "script-src": staticScripts, ...staticRest } = withoutNonce;

    expect(nonceScripts).not.toEqual(staticScripts);
    expect(nonceRest).toEqual(staticRest);
    expect(withNonce["style-src"]).toEqual(["'self'", "'unsafe-inline'"]);
  });

  it("allows eval only in development", () => {
    const development = scriptSources(
      nonceContentSecurityPolicy(
        { isDevelopment: true, siteUrl: "http://localhost:3000", apiUrl: "http://localhost:8000" },
        nonce,
      ),
    );

    expect(development).toContain("'unsafe-eval'");
    expect(development).toContain(`'nonce-${nonce}'`);
  });

  it("rejects a nonce that is short or could break out of the header", () => {
    expect(() => inlineScriptSource("short")).toThrow();
    expect(() => inlineScriptSource(`${nonce}'; script-src *`)).toThrow();
    expect(() => inlineScriptSource(`${nonce}\r\nSet-Cookie: a=b`)).toThrow();
    expect(inlineScriptSource(undefined)).toBe("'unsafe-inline'");
  });

  it("creates a fresh 128-bit base64 nonce every time", () => {
    const nonces = new Set(Array.from({ length: 50 }, () => createCspNonce()));

    expect(nonces.size).toBe(50);
    for (const value of nonces) {
      expect(value).toMatch(/^[A-Za-z0-9+/]{22}==$/);
      expect(atob(value)).toHaveLength(16);
    }
  });
});

describe("nonce routes", () => {
  it("covers only the dynamically rendered signed-in and admin areas", () => {
    for (const path of ["/dashboard", "/settings/security", "/billing/credits", "/admin/users"]) {
      expect(usesNonceCsp(path)).toBe(true);
    }
    for (const path of [
      "/",
      "/explore/education",
      "/login",
      "/oauth/consent",
      "/v/abc",
      "/pricing",
      "/integrations/mcp",
      "/dashboards",
      "/administrator",
    ]) {
      expect(usesNonceCsp(path)).toBe(false);
    }
  });

  it("lists every top-level signed-in and admin segment, and the proxy matches each of them", () => {
    const segments = [...segmentsOf("(user)"), ...segmentsOf("(super-admin)")];

    expect([...NONCE_CSP_ROUTE_PREFIXES].sort()).toEqual([...segments].sort());
    for (const segment of segments) {
      expect(config.matcher).toContain(`${segment}/:path*`);
    }
  });
});

describe("proxy content security policy", () => {
  it("sends the same nonce policy to the renderer and the browser on signed-in pages", () => {
    const response = proxy(signedInRequest("/dashboard"));
    const policy = response.headers.get(CONTENT_SECURITY_POLICY_HEADER);

    expect(policy).not.toBeNull();
    expect(response.headers.get("x-middleware-request-content-security-policy")).toBe(policy);
    expect(scriptSources(policy ?? "")).not.toContain("'unsafe-inline'");
    expect(policy).toMatch(/'nonce-[A-Za-z0-9+/]{22}=='/);
    expect(policy).toContain("frame-ancestors 'none'");
    expect(response.headers.get("x-middleware-request-x-mo-path")).toBe("/dashboard");
  });

  it("uses a new nonce for every response", () => {
    const first = proxy(signedInRequest("/admin")).headers.get(CONTENT_SECURITY_POLICY_HEADER);
    const second = proxy(signedInRequest("/admin")).headers.get(CONTENT_SECURITY_POLICY_HEADER);

    expect(first).not.toBe(second);
  });

  it("replaces a policy supplied by the caller", () => {
    const response = proxy(
      new NextRequest("https://motionile.test/settings/profile", {
        headers: {
          cookie: "__Secure-mo_auth=1",
          "content-security-policy": "script-src 'nonce-AAAAAAAAAAAAAAAAAAAAAA=='",
        },
      }),
    );

    expect(response.headers.get("x-middleware-request-content-security-policy")).not.toContain(
      "'nonce-AAAAAAAAAAAAAAAAAAAAAA=='",
    );
  });

  it("leaves static auth pages and redirects on the static policy", () => {
    expect(
      proxy(new NextRequest("https://motionile.test/login")).headers.has(
        CONTENT_SECURITY_POLICY_HEADER,
      ),
    ).toBe(false);
    const redirect = proxy(new NextRequest("https://motionile.test/library"));

    expect(redirect.headers.get("location")).toBe("https://motionile.test/login?next=%2Flibrary");
    expect(redirect.headers.has(CONTENT_SECURITY_POLICY_HEADER)).toBe(false);
  });
});
