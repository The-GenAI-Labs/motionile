"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  approveMemory,
  clearMemories,
  createMemory,
  deleteMemory,
  listMemories,
  memorySummary,
  rejectMemory,
  updateMemory,
} from "@/features/memory/api/memory.api";
import { memoryKeys } from "@/features/memory/query-keys";
import type {
  MemoryDraft,
  MemoryFilters,
  MemoryStatus,
  MemoryUpdateInput,
} from "@/features/memory/types/memory.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const useMemories = (filters: MemoryFilters) =>
  useCursorList(memoryKeys.list(filters), (cursor) => listMemories(filters, cursor));

export const useMemorySummary = () =>
  useQuery({ queryKey: memoryKeys.summary(), queryFn: memorySummary });

const useInvalidateMemory = () => {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: memoryKeys.all });
};

export const useCreateMemory = () => {
  const invalidate = useInvalidateMemory();
  return useMutation({
    mutationFn: (draft: MemoryDraft) => createMemory(draft),
    onSuccess: invalidate,
  });
};

export const useUpdateMemory = (memoryId: string) => {
  const invalidate = useInvalidateMemory();
  return useMutation({
    mutationFn: (input: MemoryUpdateInput) => updateMemory(memoryId, input),
    onSuccess: invalidate,
  });
};

export const useDeleteMemory = () => {
  const invalidate = useInvalidateMemory();
  return useMutation({
    mutationFn: (memoryId: string) => deleteMemory(memoryId),
    onSuccess: invalidate,
  });
};

export const useApproveMemory = (memoryId: string) => {
  const invalidate = useInvalidateMemory();
  return useMutation({
    mutationFn: (content?: string) => approveMemory(memoryId, content),
    onSuccess: invalidate,
  });
};

export const useRejectMemory = (memoryId: string) => {
  const invalidate = useInvalidateMemory();
  return useMutation({
    mutationFn: () => rejectMemory(memoryId),
    onSuccess: invalidate,
  });
};

export const useClearMemories = () => {
  const invalidate = useInvalidateMemory();
  return useMutation({
    mutationFn: (status?: MemoryStatus) => clearMemories(status),
    onSuccess: invalidate,
  });
};
