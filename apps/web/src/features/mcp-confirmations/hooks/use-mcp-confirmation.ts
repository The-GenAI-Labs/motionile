"use client";

import { useMutation, useQuery } from "@tanstack/react-query";

import {
  confirmAction,
  declineAction,
  readConfirmation,
} from "@/features/mcp-confirmations/api/mcp-confirmations.api";
import { mcpConfirmationKeys } from "@/features/mcp-confirmations/query-keys";

export const useMcpConfirmation = (token: string) =>
  useQuery({
    queryKey: mcpConfirmationKeys.detail(token),
    queryFn: () => readConfirmation(token),
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
  });

export const useConfirmAction = (token: string) =>
  useMutation({ mutationFn: () => confirmAction(token) });

export const useDeclineAction = (token: string) =>
  useMutation({ mutationFn: () => declineAction(token) });
