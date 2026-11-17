"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { POLL_INTERVAL_MS } from "@/features/generation/api/job-events.api";
import { deleteAsset, importJob, listAssets, uploadAsset } from "@/features/studio/api/studio.api";
import { followAssets } from "@/features/studio/api/studio-events.api";
import type { AssetCatalog, AssetFacts } from "@/features/studio/lib/document";
import { studioKeys } from "@/features/studio/query-keys";
import type {
  AssetStreamEvent,
  StreamConnection,
  StudioAsset,
  UploadProgress,
} from "@/features/studio/types/studio.types";

export const applyAssetEvent = (
  current: readonly StudioAsset[],
  event: AssetStreamEvent,
): StudioAsset[] => {
  switch (event.type) {
    case "snapshot":
      return [...event.assets];
    case "asset": {
      const exists = current.some((asset) => asset.id === event.asset.id);
      return exists
        ? current.map((asset) => (asset.id === event.asset.id ? event.asset : asset))
        : [...current, event.asset];
    }
    case "asset_removed":
      return current.filter((asset) => asset.id !== event.assetId);
  }
};

export const assetCatalogOf = (assets: readonly StudioAsset[]): AssetCatalog =>
  new Map(
    assets
      .filter((asset) => asset.status === "ready")
      .map((asset): [string, AssetFacts] => [
        asset.id,
        {
          id: asset.id,
          kind: asset.kind,
          durationMs: asset.durationMs,
          width: asset.width,
          height: asset.height,
          hasAudio: asset.hasAudio,
        },
      ]),
  );

export const useStudioAssets = (projectId: string, initialAssets: readonly StudioAsset[]) => {
  const client = useQueryClient();
  const [connection, setConnection] = useState<StreamConnection>("connecting");
  const query = useQuery({
    queryKey: studioKeys.assets(projectId),
    queryFn: async () => (await listAssets(projectId)).items,
    initialData: [...initialAssets],
    staleTime: Number.POSITIVE_INFINITY,
    refetchInterval: connection === "polling" ? POLL_INTERVAL_MS : false,
  });

  useEffect(() => {
    client.setQueryData<StudioAsset[]>(studioKeys.assets(projectId), [...initialAssets]);
  }, [client, initialAssets, projectId]);

  useEffect(() => {
    const controller = new AbortController();
    const key = studioKeys.assets(projectId);
    void followAssets(projectId, {
      signal: controller.signal,
      onState: setConnection,
      onEvent: (event) => {
        client.setQueryData<StudioAsset[]>(key, (current) => applyAssetEvent(current ?? [], event));
      },
    });
    return () => {
      controller.abort();
    };
  }, [client, projectId]);

  return { assets: query.data, connection };
};

export const useImportJob = (projectId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => importJob(projectId, jobId),
    onSuccess: (asset) => {
      client.setQueryData<StudioAsset[]>(studioKeys.assets(projectId), (current) =>
        applyAssetEvent(current ?? [], { type: "asset", asset }),
      );
    },
  });
};

export const useUploadAsset = (projectId: string) => {
  const client = useQueryClient();
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const mutation = useMutation({
    mutationFn: (file: File) => {
      setProgress({ loaded: 0, total: file.size });
      return uploadAsset(projectId, file, setProgress);
    },
    onSuccess: (asset) => {
      client.setQueryData<StudioAsset[]>(studioKeys.assets(projectId), (current) =>
        applyAssetEvent(current ?? [], { type: "asset", asset }),
      );
    },
    onSettled: () => {
      setProgress(null);
    },
  });
  return { mutation, progress };
};

export const useDeleteAsset = (projectId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (assetId: string) => deleteAsset(projectId, assetId),
    onSuccess: (_, assetId) => {
      client.setQueryData<StudioAsset[]>(studioKeys.assets(projectId), (current) =>
        applyAssetEvent(current ?? [], { type: "asset_removed", assetId }),
      );
    },
  });
};
