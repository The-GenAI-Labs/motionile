"use client";

import { useQuery } from "@tanstack/react-query";

import { listPlatforms } from "@/features/publish-composer/api/composer.api";
import { composerKeys } from "@/features/publish-composer/query-keys";

export const PLATFORMS_STALE_MS = 60_000;

export const usePublishingPlatforms = () =>
  useQuery({
    queryKey: composerKeys.platforms(),
    queryFn: listPlatforms,
    staleTime: PLATFORMS_STALE_MS,
    select: (list) => list.items,
  });
