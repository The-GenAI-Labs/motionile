"use client";

import { useSyncExternalStore } from "react";

export const FALLBACK_TIME_ZONE = "UTC";

const subscribe = (): (() => void) => () => undefined;

const browserTimeZone = (): string =>
  Intl.DateTimeFormat().resolvedOptions().timeZone || FALLBACK_TIME_ZONE;

const serverTimeZone = (): string => FALLBACK_TIME_ZONE;

export const useUserTimeZone = (): string =>
  useSyncExternalStore(subscribe, browserTimeZone, serverTimeZone);

export const localInputValue = (moment: Date): string => {
  const pad = (value: number): string => String(value).padStart(2, "0");
  return `${String(moment.getFullYear())}-${pad(moment.getMonth() + 1)}-${pad(moment.getDate())}T${pad(moment.getHours())}:${pad(moment.getMinutes())}`;
};
