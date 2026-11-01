"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { submitFeedback } from "@/features/generation/api/generation.api";
import { generationKeys } from "@/features/generation/query-keys";
import {
  buildFeedbackRequest,
  type FeedbackFormValues,
} from "@/features/generation/schemas/generation.schema";
import type { CachedJob } from "@/features/generation/types/generation.types";

export const useSubmitFeedback = (jobId: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (values: FeedbackFormValues) => submitFeedback(jobId, buildFeedbackRequest(values)),
    onSuccess: (feedback) => {
      client.setQueryData<CachedJob>(generationKeys.job(jobId), (job) =>
        job === undefined ? job : { ...job, feedback },
      );
    },
  });
};
