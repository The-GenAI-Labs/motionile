"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  disableRuntimeAsset,
  enableRuntimeAsset,
  listRuntimeAssets,
  updateRuntimeAsset,
  uploadRuntimeAsset,
} from "@/features/admin-runtime-assets/api/admin-runtime-assets.api";
import { adminRuntimeAssetKeys } from "@/features/admin-runtime-assets/query-keys";
import type {
  RuntimeAsset,
  RuntimeAssetEnabledAction,
  RuntimeAssetFilters,
  RuntimeAssetUpdateInput,
  RuntimeAssetUploadInput,
} from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

const enabledActions = {
  enable: enableRuntimeAsset,
  disable: disableRuntimeAsset,
} as const satisfies Record<RuntimeAssetEnabledAction, (assetId: string) => Promise<RuntimeAsset>>;

export const useRuntimeAssets = (filters: RuntimeAssetFilters) =>
  useCursorList(adminRuntimeAssetKeys.assetList(filters), (cursor) =>
    listRuntimeAssets(filters, cursor),
  );

export const useRefreshRuntimeAssets = () => {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: adminRuntimeAssetKeys.assets() });
};

export const useUploadRuntimeAsset = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: RuntimeAssetUploadInput) => uploadRuntimeAsset(input),
    onSuccess: () => client.invalidateQueries({ queryKey: adminRuntimeAssetKeys.assets() }),
  });
};

export const useUpdateRuntimeAsset = (assetId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: RuntimeAssetUpdateInput) => updateRuntimeAsset(assetId, input),
    onSuccess: () => client.invalidateQueries({ queryKey: adminRuntimeAssetKeys.assets() }),
  });
};

export const useSetRuntimeAssetEnabled = (assetId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (action: RuntimeAssetEnabledAction) => enabledActions[action](assetId),
    onSuccess: () => client.invalidateQueries({ queryKey: adminRuntimeAssetKeys.assets() }),
  });
};
