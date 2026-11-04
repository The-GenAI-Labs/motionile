"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { chooseSelection, getSelection } from "@/features/publishing/api/publishing.api";
import { publishingKeys } from "@/features/publishing/query-keys";
import type { SelectionChoiceInput } from "@/features/publishing/types/publishing.types";

export const useSelection = (selectionId: string) =>
  useQuery({
    queryKey: publishingKeys.selection(selectionId),
    queryFn: () => getSelection(selectionId),
    retry: false,
    staleTime: Infinity,
  });

export const useChooseSelection = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: SelectionChoiceInput) => chooseSelection(input),
    onSuccess: () => client.invalidateQueries({ queryKey: publishingKeys.accounts() }),
  });
};
