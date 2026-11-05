"use client";

import { useQuery } from "@tanstack/react-query";

import { searchCatalog } from "@/features/catalog/api/catalog.api";
import { catalogKeys } from "@/features/catalog/query-keys";
import { CATALOG_SEARCH_MIN_LENGTH } from "@/features/catalog/schemas/catalog.schema";

export const useCatalogSearch = (query: string) =>
  useQuery({
    queryKey: catalogKeys.search(query),
    queryFn: () => searchCatalog(query),
    enabled: query.trim().length >= CATALOG_SEARCH_MIN_LENGTH,
    staleTime: 60_000,
  });
