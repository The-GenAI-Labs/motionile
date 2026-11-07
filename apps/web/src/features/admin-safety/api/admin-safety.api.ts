import * as contract from "@motionile/api-contract";

import { SAFETY_PAGE_SIZE } from "@/features/admin-safety/schemas/admin-safety.schema";
import type {
  ResolveInput,
  ReviewFilters,
  SafetySettingsUpdate,
} from "@/features/admin-safety/types/admin-safety.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/admin/safety";

const reviewPath = (reviewId: string): string =>
  `${BASE}/reviews/${contract.zAdminSafetyGetSafetyReviewPath.parse({ review_id: reviewId }).review_id}`;

export const listSafetyReviews = async (filters: ReviewFilters, cursor?: string) =>
  contract.zAdminSafetyListSafetyReviewsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/reviews`, {
        authenticated: true,
        params: contract.zAdminSafetyListSafetyReviewsQuery.parse({
          ...filters,
          cursor,
          limit: SAFETY_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const getSafetyReview = async (reviewId: string) =>
  contract.zAdminSafetyGetSafetyReviewResponse.parse(
    (await apiClient.get<unknown>(reviewPath(reviewId), { authenticated: true })).data,
  );

export const resolveSafetyReview = async ({ reviewId, outcome, notes }: ResolveInput) => {
  const body =
    outcome === "approve"
      ? contract.zAdminSafetyApproveSafetyReviewBody.parse(notes === null ? null : { notes })
      : contract.zAdminSafetyRejectSafetyReviewBody.parse(notes === null ? null : { notes });
  return contract.zAdminSafetyApproveSafetyReviewResponse.parse(
    (
      await apiClient.post<unknown>(`${reviewPath(reviewId)}/${outcome}`, body, {
        authenticated: true,
      })
    ).data,
  );
};

export const getSafetyStatistics = async (days: number) =>
  contract.zAdminSafetyGetSafetyStatisticsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/statistics`, {
        authenticated: true,
        params: contract.zAdminSafetyGetSafetyStatisticsQuery.parse({ days }),
      })
    ).data,
  );

export const getSafetySettings = async () =>
  contract.zAdminSafetyGetSafetySettingsResponse.parse(
    (await apiClient.get<unknown>(`${BASE}/settings`, { authenticated: true })).data,
  );

export const updateSafetySettings = async (update: SafetySettingsUpdate) =>
  contract.zAdminSafetyUpdateSafetySettingsResponse.parse(
    (
      await apiClient.patch<unknown>(
        `${BASE}/settings`,
        contract.zAdminSafetyUpdateSafetySettingsBody.parse(update),
        { authenticated: true },
      )
    ).data,
  );
