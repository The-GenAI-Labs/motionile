import * as contract from "@motionile/api-contract";
import { z } from "zod";

import { ADMIN_PUBLISHING_PAGE_SIZE } from "@/features/admin-publishing/schemas/admin-publishing.schema";
import type {
  MonitorFilters,
  SpecUpdateInput,
} from "@/features/admin-publishing/types/admin-publishing.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/admin/publishing";

export const listMonitoredPublications = async (filters: MonitorFilters, cursor?: string) =>
  contract.zAdminPublishingListMonitoredPublicationsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/publications`, {
        authenticated: true,
        params: contract.zAdminPublishingListMonitoredPublicationsQuery.parse({
          ...filters,
          cursor,
          limit: ADMIN_PUBLISHING_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const getMonitoredPublication = async (publicationId: string) =>
  contract.zAdminPublishingGetMonitoredPublicationResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/publications/${z.uuid().parse(publicationId)}`, {
        authenticated: true,
      })
    ).data,
  );

export const reprocessTarget = async (targetId: string) =>
  contract.zAdminPublishingReprocessPublicationTargetResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/targets/${z.uuid().parse(targetId)}/reprocess`,
        undefined,
        { authenticated: true },
      )
    ).data,
  );

export const listPlatformSpecs = async () =>
  contract.zAdminPublishingListPlatformSpecsResponse.parse(
    (await apiClient.get<unknown>(`${BASE}/specs`, { authenticated: true })).data,
  );

export const updatePlatformSpec = async (input: SpecUpdateInput) =>
  contract.zAdminPublishingUpdatePlatformSpecResponse.parse(
    (
      await apiClient.patch<unknown>(
        `${BASE}/specs/${contract.zPlatform.parse(input.platform)}`,
        contract.zAdminPublishingUpdatePlatformSpecBody.parse(input.update),
        { authenticated: true },
      )
    ).data,
  );

export const getPublishingStatistics = async (days: number) =>
  contract.zAdminPublishingPublishingStatisticsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/statistics`, {
        authenticated: true,
        params: contract.zAdminPublishingPublishingStatisticsQuery.parse({ days }),
      })
    ).data,
  );
