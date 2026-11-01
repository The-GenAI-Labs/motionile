import type { Memory, MemorySummary } from "@/features/memory/types/memory.types";

export const MEMORY_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9a01";
export const PROPOSED_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9a02";
export const REJECTED_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9a03";

export const memory = (overrides: Partial<Memory> = {}): Memory => ({
  id: MEMORY_ID,
  kind: "preference",
  content: "Prefers short sentences and concrete examples",
  status: "active",
  source: "user",
  sourceRef: null,
  lastUsedAt: null,
  createdAt: "2026-10-18T09:30:00.000Z",
  updatedAt: "2026-10-18T09:30:00.000Z",
  ...overrides,
});

export const proposedMemory = memory({
  id: PROPOSED_ID,
  kind: "fact",
  content: "Teaches first-year computer science students",
  status: "proposed",
  source: "job",
  sourceRef: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9b01",
});

export const rejectedMemory = memory({
  id: REJECTED_ID,
  kind: "episodic",
  content: "Is preparing a conference talk in March",
  status: "rejected",
  source: "feedback",
});

export const summary = (overrides: Partial<MemorySummary> = {}): MemorySummary => ({
  counts: { active: 3, proposed: 1, rejected: 2 },
  maxLength: 500,
  maxPerUser: 500,
  memoryEnabled: true,
  ...overrides,
});

export const preferences = (overrides: Record<string, unknown> = {}) => ({
  captionsEnabled: true,
  defaultAspect: "16:9",
  defaultStyle: "clean-whiteboard",
  defaultVoiceId: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9c01",
  depth: "standard",
  language: "en",
  memoryEnabled: true,
  pace: "normal",
  webSearchDefault: "auto",
  ...overrides,
});
