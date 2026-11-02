"use client";

import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import {
  connectWithKey,
  disconnectAccount,
  listAccounts,
  validateAccount,
} from "@/features/publishing/api/publishing.api";
import { publishingKeys } from "@/features/publishing/query-keys";
import type {
  AccountListFilters,
  KeyConnectInput,
} from "@/features/publishing/types/publishing.types";
import { flattenCursorPages, getNextPageParam } from "@/lib/api/pagination";

const ACTIVE_ACCOUNTS: AccountListFilters = { includeDisconnected: false };

export const useAllAccounts = (filters: AccountListFilters = ACTIVE_ACCOUNTS) => {
  const query = useInfiniteQuery({
    queryKey: publishingKeys.accountList(filters),
    queryFn: ({ pageParam }) => listAccounts(filters, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam,
  });
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = query;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) {
      void fetchNextPage();
    }
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);
  return {
    accounts: flattenCursorPages(query.data?.pages),
    isPending: query.isPending,
    isLoadingAll: query.isFetchingNextPage || query.hasNextPage,
    isError: query.isError,
    error: query.error,
    refetch: query.refetch,
  };
};

const useInvalidateAccounts = () => {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: publishingKeys.accounts() });
};

export const useConnectWithKey = () => {
  const invalidate = useInvalidateAccounts();
  return useMutation({
    mutationFn: (input: KeyConnectInput) => connectWithKey(input),
    onSuccess: invalidate,
  });
};

export const useValidateAccount = () => {
  const invalidate = useInvalidateAccounts();
  return useMutation({
    mutationFn: (accountId: string) => validateAccount(accountId),
    onSuccess: invalidate,
    onError: invalidate,
  });
};

export const useDisconnectAccount = () => {
  const invalidate = useInvalidateAccounts();
  return useMutation({
    mutationFn: (accountId: string) => disconnectAccount(accountId),
    onSuccess: invalidate,
  });
};
