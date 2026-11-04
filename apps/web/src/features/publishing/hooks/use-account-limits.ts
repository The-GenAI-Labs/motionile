"use client";

import { useQueries } from "@tanstack/react-query";

import { readAccountLimits } from "@/features/publishing/api/publishing.api";
import { publishingKeys } from "@/features/publishing/query-keys";
import type { AccountLimits } from "@/features/publishing/types/publishing.types";

export const ACCOUNT_LIMITS_STALE_MS = 30_000;

export interface AccountLimitsState {
  accountId: string;
  data: AccountLimits | undefined;
  error: unknown;
  isPending: boolean;
  isError: boolean;
  isFetching: boolean;
  refetch: () => void;
}

export const useAccountLimits = (accountIds: readonly string[]): AccountLimitsState[] => {
  const results = useQueries({
    queries: accountIds.map((accountId) => ({
      queryKey: publishingKeys.accountLimits(accountId),
      queryFn: () => readAccountLimits(accountId),
      staleTime: ACCOUNT_LIMITS_STALE_MS,
    })),
  });
  return results.map((result, position) => ({
    accountId: accountIds[position] ?? "",
    data: result.data,
    error: result.error,
    isPending: result.isPending,
    isError: result.isError,
    isFetching: result.isFetching,
    refetch: () => {
      void result.refetch();
    },
  }));
};
