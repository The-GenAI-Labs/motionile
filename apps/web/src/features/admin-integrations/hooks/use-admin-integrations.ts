"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  blockClient,
  changeClientState,
  createClient,
  listClients,
} from "@/features/admin-integrations/api/admin-integrations.api";
import { adminIntegrationsKeys } from "@/features/admin-integrations/query-keys";
import type {
  BlockClientInput,
  ClientCreateInput,
  ClientFilters,
  ClientStateInput,
} from "@/features/admin-integrations/types/admin-integrations.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const useClients = (filters: ClientFilters) =>
  useCursorList(adminIntegrationsKeys.clientList(filters), (cursor) =>
    listClients(filters, cursor),
  );

const useInvalidateClients = () => {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: adminIntegrationsKeys.clients() });
};

export const useCreateClient = () => {
  const invalidate = useInvalidateClients();
  return useMutation({
    mutationFn: (input: ClientCreateInput) => createClient(input),
    gcTime: 0,
    onSuccess: invalidate,
  });
};

export const useBlockClient = () => {
  const invalidate = useInvalidateClients();
  return useMutation({
    mutationFn: (input: BlockClientInput) => blockClient(input),
    onSuccess: invalidate,
  });
};

export const useChangeClientState = () => {
  const invalidate = useInvalidateClients();
  return useMutation({
    mutationFn: (input: ClientStateInput) => changeClientState(input),
    onSuccess: invalidate,
  });
};
