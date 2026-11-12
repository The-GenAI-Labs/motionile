"use client";

import { useMutation } from "@tanstack/react-query";

import { previewBrandPronunciation } from "@/features/brand/api/brand.api";
import type { PronunciationPreviewInput } from "@/features/brand/types/brand.types";

export const usePronunciationPreview = () =>
  useMutation({
    mutationFn: (input: PronunciationPreviewInput) => previewBrandPronunciation(input),
  });
