"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getBrandPreview, requestBrandPreview } from "@/features/brand/api/brand.api";
import { brandKeys } from "@/features/brand/query-keys";
import type { BrandRenderPreview } from "@/features/brand/types/brand.types";

export const PREVIEW_POLL_MS = 3_000;
export const PREVIEW_REFRESH_LEAD_MS = 30_000;
export const PREVIEW_MIN_REFRESH_MS = 5_000;

export const previewRefetchInterval = (
  preview: BrandRenderPreview | null | undefined,
  now: number,
): number | false => {
  if (preview === null || preview === undefined) {
    return false;
  }
  if (preview.status === "pending") {
    return PREVIEW_POLL_MS;
  }
  if (preview.status !== "ready" || preview.expiresAt === null) {
    return false;
  }
  const untilRefresh = Date.parse(preview.expiresAt) - now - PREVIEW_REFRESH_LEAD_MS;
  return Math.max(untilRefresh, PREVIEW_MIN_REFRESH_MS);
};

export const useBrandRenderPreview = (profileId: string) =>
  useQuery({
    queryKey: brandKeys.renderPreview(profileId),
    queryFn: () => getBrandPreview(profileId),
    refetchInterval: (query) => previewRefetchInterval(query.state.data, Date.now()),
  });

export const useRequestBrandPreview = (profileId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => requestBrandPreview(profileId),
    onSuccess: (preview) => {
      client.setQueryData(brandKeys.renderPreview(profileId), preview);
    },
  });
};
