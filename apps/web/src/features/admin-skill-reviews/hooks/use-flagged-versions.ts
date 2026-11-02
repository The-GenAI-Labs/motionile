"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  listFlaggedVersions,
  overrideSkillVersion,
} from "@/features/admin-skill-reviews/api/admin-skill-reviews.api";
import { adminSkillReviewKeys } from "@/features/admin-skill-reviews/query-keys";
import type { OverrideInput } from "@/features/admin-skill-reviews/types/admin-skill-reviews.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const useFlaggedVersions = () =>
  useCursorList(adminSkillReviewKeys.flagged(), (cursor) => listFlaggedVersions(cursor));

export const useOverrideVersion = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ versionId, reason }: OverrideInput) => overrideSkillVersion(versionId, reason),
    onSuccess: () => client.invalidateQueries({ queryKey: adminSkillReviewKeys.all }),
  });
};
