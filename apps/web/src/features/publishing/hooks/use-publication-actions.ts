"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { creditsKeys } from "@/features/credits/query-keys";
import {
  cancelPublication,
  resolveTarget,
  retryTarget,
} from "@/features/publishing/api/publications.api";
import { useAttemptKey } from "@/features/publishing/hooks/use-attempt-key";
import { publishingKeys } from "@/features/publishing/query-keys";
import type { Publication, ResolveRequest } from "@/features/publishing/types/publication.types";

const useRecordPublication = (publicationId: string) => {
  const client = useQueryClient();
  return (publication: Publication): void => {
    client.setQueryData<Publication>(publishingKeys.publication(publicationId), publication);
    void client.invalidateQueries({ queryKey: publishingKeys.publicationLists() });
    void client.invalidateQueries({ queryKey: creditsKeys.wallet() });
  };
};

export const useCancelPublication = (publicationId: string) => {
  const record = useRecordPublication(publicationId);
  return useMutation({
    mutationFn: () => cancelPublication(publicationId),
    onSuccess: record,
  });
};

export const useRetryTarget = (publicationId: string) => {
  const record = useRecordPublication(publicationId);
  const attempt = useAttemptKey();
  return useMutation({
    mutationFn: (targetId: string) =>
      retryTarget({
        publicationId,
        targetId,
        idempotencyKey: attempt.keyFor(`retry:${targetId}`),
      }),
    onSuccess: record,
    onSettled: (_publication, failure) => {
      attempt.settle(failure);
    },
  });
};

interface ResolveInput {
  targetId: string;
  request: ResolveRequest;
}

export const useResolveTarget = (publicationId: string) => {
  const record = useRecordPublication(publicationId);
  const attempt = useAttemptKey();
  return useMutation({
    mutationFn: (input: ResolveInput) =>
      resolveTarget({
        publicationId,
        targetId: input.targetId,
        request: input.request,
        idempotencyKey: attempt.keyFor(
          `resolve:${input.targetId}:${JSON.stringify(input.request)}`,
        ),
      }),
    onSuccess: record,
    onSettled: (_publication, failure) => {
      attempt.settle(failure);
    },
  });
};
