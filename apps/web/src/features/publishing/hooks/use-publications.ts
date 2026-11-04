"use client";

import { listPublications } from "@/features/publishing/api/publications.api";
import { publishingKeys } from "@/features/publishing/query-keys";
import type { PublicationFilters } from "@/features/publishing/types/publication.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const usePublications = (filters: PublicationFilters) =>
  useCursorList(publishingKeys.publicationList(filters), (cursor) =>
    listPublications(filters, cursor),
  );
