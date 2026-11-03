"use client";

import { useQuery } from "@tanstack/react-query";

import { listPlatforms } from "@/features/publishing/api/platforms.api";
import { publishingKeys } from "@/features/publishing/query-keys";
import type { Platform } from "@/features/publishing/types/publishing.types";

const AVAILABILITY_STALE_MS = 60_000;

export const usePlatformAvailability = () => {
  const platforms = useQuery({
    queryKey: publishingKeys.platforms(),
    queryFn: listPlatforms,
    staleTime: AVAILABILITY_STALE_MS,
  });
  const items = platforms.data?.items;
  return {
    isReady: platforms.isSuccess,
    isError: platforms.isError,
    error: platforms.error,
    refetch: platforms.refetch,
    isAvailable: (platform: Platform): boolean =>
      items?.find((item) => item.platform === platform)?.available === true,
  };
};
