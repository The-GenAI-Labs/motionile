export const ACCESS_COOKIE = "__Secure-mo_at";
export const HINT_COOKIE = "__Secure-mo_auth";
export const CSRF_COOKIE = "__Secure-mo_csrf";
export const LEGACY_HINT_COOKIE = "mo_auth";
export const LEGACY_CSRF_COOKIE = "mo_csrf";

type CookieValue = { value: string } | undefined;

export interface CookieReader {
  get(name: string): CookieValue;
}

export const sessionHintFrom = (cookies: CookieReader): string | undefined =>
  cookies.get(HINT_COOKIE)?.value ?? cookies.get(LEGACY_HINT_COOKIE)?.value;

export const hasSessionCookies = (cookies: CookieReader): boolean =>
  cookies.get(ACCESS_COOKIE) !== undefined || sessionHintFrom(cookies) !== undefined;
