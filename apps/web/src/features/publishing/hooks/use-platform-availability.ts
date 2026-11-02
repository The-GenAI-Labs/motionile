"use client";

import { useFlags } from "@/features/platform/hooks/use-flags";
import { GLOBAL_PUBLISHING_FLAG, platformFlagKey } from "@/features/publishing/platforms";
import type { Platform } from "@/features/publishing/types/publishing.types";

export const usePlatformAvailability = () => {
  const flags = useFlags();
  const values = flags.data?.flags;
  const publishingOn = values?.[GLOBAL_PUBLISHING_FLAG] === true;
  return {
    isReady: flags.isSuccess,
    isError: flags.isError,
    error: flags.error,
    refetch: flags.refetch,
    isAvailable: (platform: Platform): boolean =>
      publishingOn && values[platformFlagKey(platform)] === true,
  };
};
