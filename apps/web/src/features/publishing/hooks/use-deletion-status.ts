"use client";

import { useQuery } from "@tanstack/react-query";

import { getDeletionStatus } from "@/features/publishing/api/platforms.api";
import { publishingKeys } from "@/features/publishing/query-keys";

const STALE_MS = 30_000;

export const useDeletionStatus = (code: string) =>
  useQuery({
    queryKey: publishingKeys.deletion(code),
    queryFn: () => getDeletionStatus(code),
    staleTime: STALE_MS,
  });
