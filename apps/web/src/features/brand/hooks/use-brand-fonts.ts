"use client";

import { useQuery } from "@tanstack/react-query";

import { listBrandFonts } from "@/features/brand/api/brand.api";
import { brandKeys } from "@/features/brand/query-keys";

export const BRAND_FONTS_STALE_MS = 300_000;

export const useBrandFonts = () =>
  useQuery({
    queryKey: brandKeys.fonts(),
    queryFn: listBrandFonts,
    staleTime: BRAND_FONTS_STALE_MS,
  });
