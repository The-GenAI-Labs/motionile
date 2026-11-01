import type {
  zMemoryClearedView,
  zMemoryKind,
  zMemoryStatus,
  zMemorySummaryView,
  zMemoryView,
} from "@motionile/api-contract";
import type { z } from "zod";

export type Memory = z.output<typeof zMemoryView>;
export type MemoryKind = z.output<typeof zMemoryKind>;
export type MemoryStatus = z.output<typeof zMemoryStatus>;
export type MemorySummary = z.output<typeof zMemorySummaryView>;
export type MemoryCleared = z.output<typeof zMemoryClearedView>;

export interface MemoryFilters {
  kind?: MemoryKind;
  status?: MemoryStatus;
}

export interface MemoryDraft {
  content: string;
  kind: MemoryKind;
}

export interface MemoryUpdateInput {
  content?: string;
  kind?: MemoryKind;
}
