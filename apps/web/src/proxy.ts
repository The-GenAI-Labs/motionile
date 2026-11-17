import { type NextRequest, NextResponse } from "next/server";

import { continueWithRequestHeaders } from "@/config/nonce-csp";
import { hasSessionCookies, sessionHintFrom } from "@/lib/auth/cookie-names";
import { isAuthPath, safeNextPath } from "@/lib/auth/routes";

export function proxy(request: NextRequest) {
  const path = request.nextUrl.pathname;
  const hint = Number(sessionHintFrom(request.cookies) ?? 0);
  if (isAuthPath(path)) {
    if (
      path !== "/refresh" &&
      request.nextUrl.searchParams.get("reason") !== "expired" &&
      hint > Date.now() / 1000
    )
      return NextResponse.redirect(new URL("/dashboard", request.url));
    return NextResponse.next();
  }
  const next = safeNextPath(`${path}${request.nextUrl.search}`);
  if (!hasSessionCookies(request.cookies)) {
    const url = new URL("/login", request.url);
    url.searchParams.set("next", next);
    return NextResponse.redirect(url);
  }
  const headers = new Headers(request.headers);
  headers.set("x-mo-path", next);
  return continueWithRequestHeaders(path, headers);
}

export const config = {
  matcher: [
    "/dashboard/:path*",
    "/create/:path*",
    "/jobs/:path*",
    "/library/:path*",
    "/knowledge/:path*",
    "/publications/:path*",
    "/publish/:path*",
    "/skills/:path*",
    "/brand/:path*",
    "/studio/:path*",
    "/billing/:path*",
    "/settings/:path*",
    "/admin/:path*",
    "/confirm/:path*",
    "/login",
    "/login/mfa",
    "/register",
    "/verify",
    "/forgot-password",
    "/reset-password",
    "/refresh",
  ],
};
