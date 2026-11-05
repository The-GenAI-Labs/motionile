import { NextResponse } from "next/server";

import { readPublicEnv } from "./env-schema";
import { securityHeaderOptionsFrom } from "./security-header-options";
import { buildContentSecurityPolicy, type SecurityHeaderOptions } from "./security-headers";

export const CONTENT_SECURITY_POLICY_HEADER = "Content-Security-Policy";

export const NONCE_CSP_ROUTE_PREFIXES = [
  "/dashboard",
  "/create",
  "/jobs",
  "/library",
  "/knowledge",
  "/publications",
  "/publish",
  "/skills",
  "/settings",
  "/billing",
  "/confirm",
  "/admin",
] as const;

const NONCE_BYTES = 16;

export const usesNonceCsp = (path: string): boolean =>
  NONCE_CSP_ROUTE_PREFIXES.some((prefix) => path === prefix || path.startsWith(`${prefix}/`));

export const createCspNonce = (): string => {
  const bytes = crypto.getRandomValues(new Uint8Array(NONCE_BYTES));
  return btoa(String.fromCharCode(...bytes));
};

export const nonceContentSecurityPolicy = (
  options: SecurityHeaderOptions,
  scriptNonce: string,
): string => buildContentSecurityPolicy({ ...options, scriptNonce });

const requestSecurityOptions = (): SecurityHeaderOptions =>
  securityHeaderOptionsFrom(readPublicEnv(), process.env.NODE_ENV === "development");

export const continueWithRequestHeaders = (path: string, requestHeaders: Headers): NextResponse => {
  if (!usesNonceCsp(path)) {
    return NextResponse.next({ request: { headers: requestHeaders } });
  }
  const policy = nonceContentSecurityPolicy(requestSecurityOptions(), createCspNonce());
  requestHeaders.set(CONTENT_SECURITY_POLICY_HEADER, policy);
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set(CONTENT_SECURITY_POLICY_HEADER, policy);
  return response;
};
