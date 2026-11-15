"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import * as api from "@/features/reauthentication/api/reauthentication.api";
import { reauthenticationKeys } from "@/features/reauthentication/query-keys";

const FORGET_IMMEDIATELY = 0;

export const useReauthenticationStatus = (enabled: boolean) =>
  useQuery({
    queryKey: reauthenticationKeys.status(),
    queryFn: api.reauthenticationStatus,
    enabled,
    staleTime: 0,
  });

export const useRequestReauthenticationCode = () =>
  useMutation({
    mutationKey: reauthenticationKeys.code(),
    mutationFn: api.requestReauthenticationCode,
  });

export const useReauthenticate = () => {
  const client = useQueryClient();
  return useMutation({
    mutationKey: reauthenticationKeys.confirm(),
    mutationFn: api.reauthenticate,
    gcTime: FORGET_IMMEDIATELY,
    onSuccess: () => client.invalidateQueries({ queryKey: reauthenticationKeys.status() }),
  });
};
