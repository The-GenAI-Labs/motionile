"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  listFontLibrary,
  updateFontLibraryEntry,
} from "@/features/admin-brand-fonts/api/admin-brand-fonts.api";
import { adminBrandFontKeys } from "@/features/admin-brand-fonts/query-keys";
import type { FontUpdate } from "@/features/admin-brand-fonts/types/admin-brand-fonts.types";

export const useFontLibrary = () =>
  useQuery({ queryKey: adminBrandFontKeys.list(), queryFn: listFontLibrary });

export const useUpdateFont = (key: string) => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (update: FontUpdate) => updateFontLibraryEntry(key, update),
    onSuccess: () => client.invalidateQueries({ queryKey: adminBrandFontKeys.all }),
  });
};
