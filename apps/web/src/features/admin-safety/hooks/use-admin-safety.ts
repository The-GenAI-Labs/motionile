"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  getSafetyReview,
  getSafetySettings,
  getSafetyStatistics,
  listSafetyReviews,
  resolveSafetyReview,
  updateSafetySettings,
} from "@/features/admin-safety/api/admin-safety.api";
import { isVersionConflict } from "@/features/admin-safety/errors";
import { adminSafetyKeys } from "@/features/admin-safety/query-keys";
import type {
  ResolveInput,
  ReviewFilters,
  SafetySettingsUpdate,
} from "@/features/admin-safety/types/admin-safety.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const useSafetyReviews = (filters: ReviewFilters) =>
  useCursorList(adminSafetyKeys.list(filters), (cursor) => listSafetyReviews(filters, cursor));

export const useSafetyReview = (reviewId: string) =>
  useQuery({
    queryKey: adminSafetyKeys.review(reviewId),
    queryFn: () => getSafetyReview(reviewId),
  });

export const useResolveSafetyReview = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: ResolveInput) => resolveSafetyReview(input),
    onSuccess: (review) => {
      client.setQueryData(adminSafetyKeys.review(review.id), review);
      return client.invalidateQueries({ queryKey: adminSafetyKeys.all });
    },
  });
};

export const useSafetyStatistics = (days: number) =>
  useQuery({
    queryKey: adminSafetyKeys.statistics(days),
    queryFn: () => getSafetyStatistics(days),
  });

export const useSafetySettings = () =>
  useQuery({ queryKey: adminSafetyKeys.settings(), queryFn: getSafetySettings });

export const useUpdateSafetySettings = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (update: SafetySettingsUpdate) => updateSafetySettings(update),
    onSuccess: (settings) => {
      client.setQueryData(adminSafetyKeys.settings(), settings);
    },
    onError: (error) => {
      if (isVersionConflict(error)) {
        void client.invalidateQueries({ queryKey: adminSafetyKeys.settings() });
      }
    },
  });
};
