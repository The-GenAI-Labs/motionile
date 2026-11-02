import * as contract from "@motionile/api-contract";
import { z } from "zod";

import { MEMORY_PAGE_SIZE } from "@/features/memory/schemas/memory.schema";
import type {
  MemoryDraft,
  MemoryFilters,
  MemoryStatus,
  MemoryUpdateInput,
} from "@/features/memory/types/memory.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/memory";

const pathId = (value: string): string => z.uuid().parse(value);

export const listMemories = async (filters: MemoryFilters, cursor?: string) =>
  contract.zMemoryListMemoriesResponse.parse(
    (
      await apiClient.get<unknown>(BASE, {
        authenticated: true,
        params: contract.zMemoryListMemoriesQuery.parse({
          ...filters,
          cursor,
          limit: MEMORY_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const memorySummary = async () =>
  contract.zMemoryGetMemorySummaryResponse.parse(
    (await apiClient.get<unknown>(`${BASE}/summary`, { authenticated: true })).data,
  );

export const createMemory = async (draft: MemoryDraft) =>
  contract.zMemoryCreateMemoryResponse.parse(
    (
      await apiClient.post<unknown>(BASE, contract.zMemoryCreateMemoryBody.parse(draft), {
        authenticated: true,
      })
    ).data,
  );

export const updateMemory = async (memoryId: string, input: MemoryUpdateInput) =>
  contract.zMemoryUpdateMemoryResponse.parse(
    (
      await apiClient.patch<unknown>(
        `${BASE}/${pathId(memoryId)}`,
        contract.zMemoryUpdateMemoryBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const deleteMemory = async (memoryId: string): Promise<void> => {
  await apiClient.delete(`${BASE}/${pathId(memoryId)}`, { authenticated: true });
};

export const approveMemory = async (memoryId: string, content?: string) =>
  contract.zMemoryApproveMemoryResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/${pathId(memoryId)}/approve`,
        contract.zMemoryApproveMemoryBody.parse(content === undefined ? {} : { content }),
        { authenticated: true },
      )
    ).data,
  );

export const rejectMemory = async (memoryId: string) =>
  contract.zMemoryRejectMemoryResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/${pathId(memoryId)}/reject`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const clearMemories = async (status?: MemoryStatus) =>
  contract.zMemoryClearMemoriesResponse.parse(
    (
      await apiClient.delete<unknown>(BASE, {
        authenticated: true,
        params: contract.zMemoryClearMemoriesQuery.parse({ status }),
      })
    ).data,
  );
