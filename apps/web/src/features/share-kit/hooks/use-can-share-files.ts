"use client";

import { useSyncExternalStore } from "react";

import { canShareVideoFiles } from "@/features/share-kit/clipboard";

const subscribe = (): (() => void) => () => undefined;

const serverSnapshot = (): boolean => false;

export const useCanShareFiles = (): boolean =>
  useSyncExternalStore(subscribe, canShareVideoFiles, serverSnapshot);
