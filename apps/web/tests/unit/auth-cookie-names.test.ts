import { NextRequest } from "next/server";
import { afterEach, describe, expect, it } from "vitest";

import {
  ACCESS_COOKIE,
  CSRF_COOKIE,
  hasSessionCookies,
  HINT_COOKIE,
  LEGACY_CSRF_COOKIE,
  LEGACY_HINT_COOKIE,
  sessionHintFrom,
} from "@/lib/auth/cookie-names";
import { readAccessExpiry, readCsrfToken, readSessionHint } from "@/lib/auth/cookies";
import { proxy } from "@/proxy";

const reader = (values: Readonly<Record<string, string>>) => {
  const entries = new Map(Object.entries(values));
  return {
    get: (name: string) => {
      const value = entries.get(name);
      return value === undefined ? undefined : { value };
    },
  };
};

const clearCookies = () => {
  for (const name of [HINT_COOKIE, CSRF_COOKIE]) document.cookie = `${name}=; Max-Age=0; Secure`;
  for (const name of [LEGACY_HINT_COOKIE, LEGACY_CSRF_COOKIE])
    document.cookie = `${name}=; Max-Age=0`;
};

afterEach(clearCookies);

describe("session cookie names", () => {
  it("uses the __Secure- prefix for every Motionile cookie", () => {
    expect([ACCESS_COOKIE, HINT_COOKIE, CSRF_COOKIE]).toEqual([
      "__Secure-mo_at",
      "__Secure-mo_auth",
      "__Secure-mo_csrf",
    ]);
  });

  it("reads the new hint first and the old hint only as a fallback on the server", () => {
    expect(sessionHintFrom(reader({ [HINT_COOKIE]: "20", [LEGACY_HINT_COOKIE]: "10" }))).toBe("20");
    expect(sessionHintFrom(reader({ [LEGACY_HINT_COOKIE]: "10" }))).toBe("10");
    expect(sessionHintFrom(reader({}))).toBeUndefined();
  });

  it("treats the access cookie or either hint as a session", () => {
    expect(hasSessionCookies(reader({ [ACCESS_COOKIE]: "jwt" }))).toBe(true);
    expect(hasSessionCookies(reader({ [LEGACY_HINT_COOKIE]: "1" }))).toBe(true);
    expect(hasSessionCookies(reader({ unrelated: "1" }))).toBe(false);
  });

  it("reads the new browser cookies before the old ones", () => {
    document.cookie = `${LEGACY_HINT_COOKIE}=1000`;
    document.cookie = `${LEGACY_CSRF_COOKIE}=old-token`;
    expect(readSessionHint()).toBe("1000");
    expect(readCsrfToken()).toBe("old-token");
    expect(readAccessExpiry()).toBe(1_000_000);

    document.cookie = `${HINT_COOKIE}=2000; Secure`;
    document.cookie = `${CSRF_COOKIE}=new-token; Secure`;
    expect(readSessionHint()).toBe("2000");
    expect(readCsrfToken()).toBe("new-token");
    expect(readAccessExpiry()).toBe(2_000_000);
  });

  it("lets a browser that still holds only the old hint through the proxy", () => {
    const legacy = proxy(
      new NextRequest("https://motionile.test/dashboard", { headers: { cookie: "mo_auth=1" } }),
    );
    const signedOut = proxy(new NextRequest("https://motionile.test/dashboard"));

    expect(legacy.headers.get("location")).toBeNull();
    expect(signedOut.headers.get("location")).toContain("/login?next=");
  });
});
