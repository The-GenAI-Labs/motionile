"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  getMonitoredPublication,
  getPublishingStatistics,
  listMonitoredPublications,
  listPlatformSpecs,
  reprocessTarget,
  updatePlatformSpec,
} from "@/features/admin-publishing/api/admin-publishing.api";
import { isSpecVersionConflict } from "@/features/admin-publishing/errors";
import { adminPublishingKeys } from "@/features/admin-publishing/query-keys";
import type {
  MonitorFilters,
  SpecUpdateInput,
} from "@/features/admin-publishing/types/admin-publishing.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const useMonitoredPublications = (filters: MonitorFilters) =>
  useCursorList(adminPublishingKeys.list(filters), (cursor) =>
    listMonitoredPublications(filters, cursor),
  );

export const useMonitoredPublication = (publicationId: string) =>
  useQuery({
    queryKey: adminPublishingKeys.detail(publicationId),
    queryFn: () => getMonitoredPublication(publicationId),
  });

export const useReprocessTarget = (publicationId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (targetId: string) => reprocessTarget(targetId),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: adminPublishingKeys.detail(publicationId) });
      await client.invalidateQueries({ queryKey: adminPublishingKeys.lists() });
    },
  });
};

export const usePlatformSpecs = () =>
  useQuery({ queryKey: adminPublishingKeys.specs(), queryFn: listPlatformSpecs });

export const useUpdatePlatformSpec = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: SpecUpdateInput) => updatePlatformSpec(input),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: adminPublishingKeys.specs() });
    },
    onError: async (error) => {
      if (isSpecVersionConflict(error)) {
        await client.invalidateQueries({ queryKey: adminPublishingKeys.specs() });
      }
    },
  });
};

export const usePublishingStatistics = (days: number) =>
  useQuery({
    queryKey: adminPublishingKeys.statistics(days),
    queryFn: () => getPublishingStatistics(days),
  });
