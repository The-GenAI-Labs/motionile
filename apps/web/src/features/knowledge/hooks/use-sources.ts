"use client";

import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";

import {
  addUrlSource,
  deleteSource,
  listSources,
  previewSource,
  refreshSource,
  uploadDocumentSource,
} from "@/features/knowledge/api/knowledge.api";
import { knowledgeKeys } from "@/features/knowledge/query-keys";
import { isSourceActive } from "@/features/knowledge/schemas/knowledge.schema";
import type { UploadInput } from "@/features/knowledge/types/knowledge.types";
import { flattenCursorPages, getNextPageParam } from "@/lib/api/pagination";

export const SOURCE_POLL_INTERVAL_MS = 3_000;

export const useSources = () =>
  useInfiniteQuery({
    queryKey: knowledgeKeys.sourceList(),
    queryFn: ({ pageParam }) => listSources(pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam,
    refetchInterval: (query) =>
      flattenCursorPages(query.state.data?.pages).some(isSourceActive)
        ? SOURCE_POLL_INTERVAL_MS
        : false,
  });

const useInvalidateSources = () => {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: knowledgeKeys.sources() });
};

export const useAddUrlSource = () => {
  const invalidate = useInvalidateSources();
  return useMutation({ mutationFn: (url: string) => addUrlSource(url), onSuccess: invalidate });
};

export const useUploadSource = () => {
  const invalidate = useInvalidateSources();
  const [progress, setProgress] = useState<number | null>(null);
  const mutation = useMutation({
    mutationFn: (input: UploadInput) => {
      setProgress(0);
      return uploadDocumentSource(input, setProgress);
    },
    onSuccess: invalidate,
    onSettled: () => {
      setProgress(null);
    },
  });
  return { upload: mutation.mutateAsync, isUploading: mutation.isPending, progress };
};

export const useRefreshSource = () => {
  const invalidate = useInvalidateSources();
  return useMutation({
    mutationFn: (sourceId: string) => refreshSource(sourceId),
    onSuccess: invalidate,
  });
};

export const useDeleteSource = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (sourceId: string) => deleteSource(sourceId),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: knowledgeKeys.sources() });
      client.removeQueries({ queryKey: knowledgeKeys.previews() });
    },
  });
};

export const useSourcePreview = (sourceId: string, offset: number) =>
  useQuery({
    queryKey: knowledgeKeys.preview(sourceId, offset),
    queryFn: () => previewSource(sourceId, offset),
    placeholderData: keepPreviousData,
  });
