"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { creditsKeys } from "@/features/credits/query-keys";
import { publishPublication } from "@/features/publish-composer/api/composer.api";
import { isRetryableCode } from "@/features/publish-composer/errors";
import type { Publication } from "@/features/publish-composer/types/composer.types";

interface PendingKey {
  publicationId: string;
  key: string;
}

export const usePublishPublication = () => {
  const client = useQueryClient();
  const pending = useRef<PendingKey | null>(null);
  const mutation = useMutation({
    mutationFn: (input: { publicationId: string; idempotencyKey: string }) =>
      publishPublication(input),
  });

  const publish = async (publicationId: string): Promise<Publication | null> => {
    const previous = pending.current;
    const key = previous?.publicationId === publicationId ? previous.key : crypto.randomUUID();
    pending.current = { publicationId, key };
    try {
      const publication = await mutation.mutateAsync({ publicationId, idempotencyKey: key });
      pending.current = null;
      void client.invalidateQueries({ queryKey: creditsKeys.wallet() });
      return publication;
    } catch (failure) {
      if (!isRetryableCode(failure)) {
        pending.current = null;
      }
      return null;
    }
  };

  return { publish, error: mutation.error, isPublishing: mutation.isPending };
};
