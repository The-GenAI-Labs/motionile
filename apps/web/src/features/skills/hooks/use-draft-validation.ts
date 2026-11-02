"use client";

import { type Control, useWatch } from "react-hook-form";

import { useDraftValidation } from "@/features/skills/hooks/use-skills";
import {
  skillFormSchema,
  type SkillFormValues,
  toSkillDraft,
  VALIDATION_DEBOUNCE_MS,
} from "@/features/skills/schemas/skills.schema";
import { useDebouncedValue } from "@/lib/hooks/use-debounced-value";

export const useSkillDraftValidation = (control: Control<SkillFormValues>) => {
  const values = useWatch({ control });
  const serialized = useDebouncedValue(JSON.stringify(values), VALIDATION_DEBOUNCE_MS);
  const parsed = skillFormSchema.safeParse(JSON.parse(serialized));
  const draft = parsed.success ? toSkillDraft(parsed.data) : null;
  const query = useDraftValidation(draft);
  return {
    report: draft === null ? null : (query.data ?? null),
    isChecking: draft !== null && query.isFetching,
    isFailed: draft !== null && query.isError,
    error: query.error,
  };
};
