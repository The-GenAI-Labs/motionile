"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { creditsKeys } from "@/features/credits/query-keys";
import { POLL_INTERVAL_MS } from "@/features/generation/api/job-events.api";
import { useAttemptKey } from "@/features/publishing/hooks/use-attempt-key";
import {
  cancelExport,
  createExport,
  estimateExport,
  getExport,
  listExports,
} from "@/features/studio/api/studio.api";
import { followExport } from "@/features/studio/api/studio-events.api";
import { studioKeys } from "@/features/studio/query-keys";
import { isExportActive } from "@/features/studio/schemas/studio.schema";
import type {
  ExportResolution,
  StreamConnection,
  StudioExport,
} from "@/features/studio/types/studio.types";
import { getNextPageParam } from "@/lib/api/pagination";

export const useExportEstimate = (
  projectId: string,
  resolution: ExportResolution,
  version: number,
  enabled: boolean,
) =>
  useQuery({
    queryKey: studioKeys.estimate(projectId, resolution, version),
    queryFn: () => estimateExport(projectId, resolution),
    enabled,
    retry: false,
  });

export const useExports = (projectId: string, enabled: boolean) =>
  useInfiniteQuery({
    queryKey: studioKeys.exportList(projectId),
    queryFn: ({ pageParam }) => listExports(projectId, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam,
    enabled,
  });

interface CreateExportInput {
  submission: string;
  resolution: ExportResolution;
  baseVersion: number;
}

export const useCreateExport = (projectId: string) => {
  const client = useQueryClient();
  const attempt = useAttemptKey();
  return useMutation({
    mutationFn: ({ submission, resolution, baseVersion }: CreateExportInput) =>
      createExport(
        projectId,
        resolution,
        baseVersion,
        attempt.keyFor(`${submission}:${resolution}:${baseVersion.toString()}`),
      ),
    onSuccess: (view) => {
      attempt.settle();
      client.setQueryData(studioKeys.exportDetail(view.id), view);
      void client.invalidateQueries({ queryKey: studioKeys.exportList(projectId) });
      void client.invalidateQueries({ queryKey: creditsKeys.wallet() });
    },
    onError: (error) => {
      attempt.settle(error);
    },
  });
};

export const useExportLive = (exportId: string | null) => {
  const client = useQueryClient();
  const [connection, setConnection] = useState<StreamConnection>("connecting");
  const query = useQuery({
    queryKey: studioKeys.exportDetail(exportId ?? "none"),
    queryFn: () => getExport(exportId ?? ""),
    enabled: exportId !== null,
    refetchInterval: (state) =>
      connection === "polling" && state.state.data !== undefined && isExportActive(state.state.data)
        ? POLL_INTERVAL_MS
        : false,
  });
  const active = query.data === undefined || isExportActive(query.data);

  useEffect(() => {
    if (exportId === null || !active) {
      return undefined;
    }
    const controller = new AbortController();
    void followExport(exportId, {
      signal: controller.signal,
      onState: setConnection,
      onEvent: (event) => {
        client.setQueryData<StudioExport>(studioKeys.exportDetail(exportId), event.view);
        if (!isExportActive(event.view)) {
          void client.invalidateQueries({ queryKey: studioKeys.exports(event.view.projectId) });
          void client.invalidateQueries({ queryKey: creditsKeys.wallet() });
        }
      },
    });
    return () => {
      controller.abort();
    };
  }, [active, client, exportId]);

  const refresh = (): void => {
    void query.refetch();
  };

  return { view: query.data, connection: active ? connection : null, refresh };
};

export const useCancelExport = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (exportId: string) => cancelExport(exportId),
    onSuccess: (view) => {
      client.setQueryData(studioKeys.exportDetail(view.id), view);
      void client.invalidateQueries({ queryKey: studioKeys.exportList(view.projectId) });
      void client.invalidateQueries({ queryKey: creditsKeys.wallet() });
    },
  });
};
