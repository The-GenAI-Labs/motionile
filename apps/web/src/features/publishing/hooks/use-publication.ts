"use client";

import { useQuery } from "@tanstack/react-query";

import { getPublication } from "@/features/publishing/api/publications.api";
import { publishingKeys } from "@/features/publishing/query-keys";
import { isPublicationSettled } from "@/features/publishing/schemas/publication.schema";

export const PUBLICATION_STALE_MS = 5_000;

interface UsePublicationOptions {
  pollMs?: number | false;
}

export const usePublication = (
  publicationId: string,
  { pollMs = false }: UsePublicationOptions = {},
) =>
  useQuery({
    queryKey: publishingKeys.publication(publicationId),
    queryFn: () => getPublication(publicationId),
    staleTime: PUBLICATION_STALE_MS,
    refetchInterval: (query) =>
      query.state.data !== undefined && isPublicationSettled(query.state.data) ? false : pollMs,
  });
