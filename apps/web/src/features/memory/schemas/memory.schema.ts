import { zMemoryKind, zMemoryStatus } from "@motionile/api-contract";
import { z } from "zod";

import type { MemoryKind, MemoryStatus } from "@/features/memory/types/memory.types";

export const MEMORY_MAX_LENGTH = 500;
export const MEMORY_PAGE_SIZE = 20;
export const MEMORY_INBOX_PAGE_SIZE = 20;

export const memoryKindSchema = zMemoryKind;
export const memoryStatusSchema = zMemoryStatus;

export const memoryKindLabels = {
  preference: "Preference",
  fact: "Fact",
  episodic: "Project or event",
} as const satisfies Record<MemoryKind, string>;

export const memoryKindHints = {
  preference: "How you like videos made, for example short sentences and concrete examples.",
  fact: "A stable fact about your audience or field.",
  episodic: "A lasting project or event that videos should know about.",
} as const satisfies Record<MemoryKind, string>;

export const memoryStatusLabels = {
  proposed: "Waiting for approval",
  active: "Active",
  rejected: "Rejected",
} as const satisfies Record<MemoryStatus, string>;

export const memorySourceLabels = {
  user: "Added by you",
  job: "Suggested after a video",
  feedback: "Suggested from your feedback",
  import: "Imported",
} as const satisfies Record<string, string>;

export const memoryKinds = memoryKindSchema.options;
export const listedMemoryStatuses = [
  "active",
  "rejected",
] as const satisfies readonly MemoryStatus[];

export const memoryFormSchema = (maxLength: number) =>
  z.object({
    kind: memoryKindSchema,
    content: z
      .string()
      .trim()
      .min(1, "Write what Motionile should remember.")
      .max(maxLength, `Keep it to ${String(maxLength)} characters or fewer.`),
  });

export type MemoryFormValues = z.input<ReturnType<typeof memoryFormSchema>>;

export const effectiveMaxLength = (maxLength: number | undefined): number =>
  Math.min(maxLength ?? MEMORY_MAX_LENGTH, MEMORY_MAX_LENGTH);

export const parseKind = (value: string): MemoryKind | undefined => {
  const parsed = memoryKindSchema.safeParse(value);
  return parsed.success ? parsed.data : undefined;
};

export const parseStatus = (value: string): MemoryStatus | undefined => {
  const parsed = memoryStatusSchema.safeParse(value);
  return parsed.success ? parsed.data : undefined;
};

const LABEL_LENGTH = 48;

export const memoryLabel = (content: string): string =>
  content.length <= LABEL_LENGTH ? content : `${content.slice(0, LABEL_LENGTH).trimEnd()}...`;
