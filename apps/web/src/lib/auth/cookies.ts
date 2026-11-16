import {
  CSRF_COOKIE,
  HINT_COOKIE,
  LEGACY_CSRF_COOKIE,
  LEGACY_HINT_COOKIE,
} from "@/lib/auth/cookie-names";

export const readCookie = (name: string): string | null => {
  if (typeof document === "undefined") return null;
  const value = document.cookie.split("; ").find((cookie) => cookie.startsWith(`${name}=`));
  if (!value) return null;
  try {
    return decodeURIComponent(value.slice(name.length + 1));
  } catch {
    return null;
  }
};

export const readSessionHint = (): string | null =>
  readCookie(HINT_COOKIE) ?? readCookie(LEGACY_HINT_COOKIE);

export const readCsrfToken = (): string | null =>
  readCookie(CSRF_COOKIE) ?? readCookie(LEGACY_CSRF_COOKIE);

export const readAccessExpiry = (): number | null => {
  const value = readSessionHint();
  if (!value || !/^\d+$/.test(value)) return null;
  const seconds = Number(value);
  return Number.isSafeInteger(seconds) && seconds > 0 ? seconds * 1000 : null;
};
