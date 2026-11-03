"use client";

import { parseAsString, parseAsStringLiteral, useQueryStates } from "nuqs";

import { publicationStatuses } from "@/features/publishing/schemas/publication.schema";
import type { PublicationFilters } from "@/features/publishing/types/publication.types";

export const publicationFilterParsers = {
  status: parseAsStringLiteral(publicationStatuses),
  job: parseAsString.withDefault(""),
};

export const usePublicationFilterState = () =>
  useQueryStates(publicationFilterParsers, { history: "replace" });

type FilterState = ReturnType<typeof usePublicationFilterState>[0];

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const toPublicationFilters = (state: FilterState): PublicationFilters => ({
  ...(state.status === null ? {} : { status: state.status }),
  ...(UUID_PATTERN.test(state.job.trim()) ? { jobId: state.job.trim() } : {}),
});
