"use client";

import { useQuery } from "@tanstack/react-query";

import { listFormats } from "@/features/generation/api/formats.api";
import { generationKeys } from "@/features/generation/query-keys";
import { DEFAULT_VIDEO_TYPE } from "@/features/generation/schemas/generation.schema";
import type { VideoFormat } from "@/features/generation/types/generation.types";

export const FORMATS_STALE_MS = 300_000;

export const useFormats = (enabled = true) => {
  const query = useQuery({
    queryKey: generationKeys.formats(),
    queryFn: listFormats,
    staleTime: FORMATS_STALE_MS,
    enabled,
  });
  return {
    formats: query.data?.items ?? [],
    defaultVideoType: query.data?.defaultVideoType ?? DEFAULT_VIDEO_TYPE,
    isPending: query.isPending,
    isError: query.isError,
    refetch: query.refetch,
  };
};

export const findFormat = (
  formats: readonly VideoFormat[],
  slug: string | null | undefined,
): VideoFormat | null => formats.find((format) => format.slug === slug) ?? null;

export const durationRangeOf = (
  format: VideoFormat | null,
): { min: number; max: number } | null => {
  if (format === null || format.durationPresetsS.length === 0) {
    return null;
  }
  return {
    min: Math.min(...format.durationPresetsS),
    max: Math.max(...format.durationPresetsS),
  };
};
