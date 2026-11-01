import type { SkillDraft, SkillFilters } from "@/features/skills/types/skills.types";

export const skillKeys = {
  all: ["skills"] as const,
  lists: () => [...skillKeys.all, "list"] as const,
  list: (filters: SkillFilters) => [...skillKeys.lists(), filters] as const,
  details: () => [...skillKeys.all, "detail"] as const,
  detail: (skillId: string) => [...skillKeys.details(), skillId] as const,
  versionLists: () => [...skillKeys.all, "versions"] as const,
  versions: (skillId: string) => [...skillKeys.versionLists(), skillId] as const,
  versionDetails: () => [...skillKeys.all, "version"] as const,
  version: (skillId: string, number: number) =>
    [...skillKeys.versionDetails(), skillId, number] as const,
  tries: () => [...skillKeys.all, "try"] as const,
  try: (skillId: string) => [...skillKeys.tries(), skillId] as const,
  draftValidations: () => [...skillKeys.all, "draft-validation"] as const,
  draftValidation: (draft: SkillDraft | null) => [...skillKeys.draftValidations(), draft] as const,
};
