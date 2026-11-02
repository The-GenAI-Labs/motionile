import type { MemoryFilters } from "@/features/memory/types/memory.types";

export const memoryKeys = {
  all: ["memory"] as const,
  lists: () => [...memoryKeys.all, "list"] as const,
  list: (filters: MemoryFilters) => [...memoryKeys.lists(), filters] as const,
  summary: () => [...memoryKeys.all, "summary"] as const,
};
