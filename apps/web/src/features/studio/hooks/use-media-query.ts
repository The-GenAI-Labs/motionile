"use client";

import { useSyncExternalStore } from "react";

export const WIDE_EDITOR_QUERY = "(min-width: 1024px)";

const subscribeTo = (query: string) => (listener: () => void) => {
  if (typeof window.matchMedia !== "function") {
    return () => undefined;
  }
  const list = window.matchMedia(query);
  list.addEventListener("change", listener);
  return () => {
    list.removeEventListener("change", listener);
  };
};

const matches = (query: string, fallback: boolean): boolean =>
  typeof window.matchMedia === "function" ? window.matchMedia(query).matches : fallback;

export const useMediaQuery = (query: string, serverValue: boolean): boolean =>
  useSyncExternalStore(
    subscribeTo(query),
    () => matches(query, serverValue),
    () => serverValue,
  );
