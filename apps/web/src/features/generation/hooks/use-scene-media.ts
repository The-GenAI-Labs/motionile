"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  listJobMedia,
  resolveStock,
  searchStock,
  uploadSceneImage,
} from "@/features/generation/api/scene-media.api";
import { generationKeys } from "@/features/generation/query-keys";
import type {
  SceneUpload,
  StockItem,
  StockKind,
  StockProvider,
  StockQuery,
} from "@/features/generation/types/generation.types";

export const STOCK_SEARCH_STALE_MS = 300_000;
export const STOCK_QUERY_MIN_CHARS = 2;

export const useJobMedia = (jobId: string, enabled = true) =>
  useQuery({
    queryKey: generationKeys.media(jobId),
    queryFn: () => listJobMedia(jobId),
    enabled,
  });

const EMPTY_STOCK_QUERY: StockQuery = { q: "", kind: "photo", orientation: "landscape", page: 1 };

export const useStockSearch = (query: StockQuery | null) =>
  useQuery({
    queryKey: generationKeys.stockSearch(query ?? EMPTY_STOCK_QUERY),
    queryFn: () => searchStock(query ?? EMPTY_STOCK_QUERY),
    enabled: query !== null && query.q.trim().length >= STOCK_QUERY_MIN_CHARS,
    placeholderData: keepPreviousData,
    staleTime: STOCK_SEARCH_STALE_MS,
  });

export const useStockItem = (
  provider: StockProvider | null,
  stockId: string | null,
  kind: StockKind,
) =>
  useQuery({
    queryKey: generationKeys.stockItem(provider ?? "pexels", stockId ?? ""),
    queryFn: async () => {
      if (provider === null || stockId === null) {
        return null;
      }
      return (await resolveStock({ provider, stockId, kind })).item;
    },
    enabled: provider !== null && stockId !== null,
    staleTime: Infinity,
  });

export const useChooseStock = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (item: StockItem) =>
      resolveStock({ provider: item.provider, stockId: item.stockId, kind: item.kind }),
    onSuccess: (resolved) => {
      client.setQueryData(
        generationKeys.stockItem(resolved.item.provider, resolved.item.stockId),
        resolved.item,
      );
    },
  });
};

export const useSceneUpload = (assetId: string | null) =>
  useQuery<SceneUpload | null>({
    queryKey: generationKeys.sceneUpload(assetId ?? ""),
    queryFn: () => Promise.resolve(null),
    enabled: false,
    staleTime: Infinity,
  });

export const useUploadSceneImage = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: { file: File; rightsAttested: boolean }) => uploadSceneImage(input),
    onSuccess: (upload) => {
      client.setQueryData(generationKeys.sceneUpload(upload.assetId), upload);
    },
  });
};
