"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { useSignIn } from "@/features/auth/hooks/use-auth-mutations";
import { authKeys } from "@/features/auth/query-keys";
import * as api from "@/features/mfa/api/mfa.api";
import { mfaKeys } from "@/features/mfa/query-keys";

const FORGET_IMMEDIATELY = 0;

export const useMfaStatus = () => useQuery({ queryKey: mfaKeys.status(), queryFn: api.mfaStatus });

export const useVerifyMfa = () =>
  useMutation({
    mutationKey: mfaKeys.verify(),
    mutationFn: api.verifyMfa,
    gcTime: FORGET_IMMEDIATELY,
    onSuccess: useSignIn(),
  });

export const useSetupTotp = () =>
  useMutation({
    mutationKey: mfaKeys.setup(),
    mutationFn: api.setupTotp,
    gcTime: FORGET_IMMEDIATELY,
  });

export const useConfirmTotp = () => {
  const client = useQueryClient();
  return useMutation({
    mutationKey: mfaKeys.confirm(),
    mutationFn: api.confirmTotp,
    gcTime: FORGET_IMMEDIATELY,
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: mfaKeys.status() }),
        client.invalidateQueries({ queryKey: authKeys.sessions() }),
      ]),
  });
};

export const useRegenerateRecoveryCodes = () => {
  const client = useQueryClient();
  return useMutation({
    mutationKey: mfaKeys.regenerate(),
    mutationFn: api.regenerateRecoveryCodes,
    gcTime: FORGET_IMMEDIATELY,
    onSuccess: () => client.invalidateQueries({ queryKey: mfaKeys.status() }),
  });
};

export const useDisableMfa = () => {
  const client = useQueryClient();
  return useMutation({
    mutationKey: mfaKeys.disable(),
    mutationFn: api.disableMfa,
    gcTime: FORGET_IMMEDIATELY,
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: mfaKeys.status() }),
        client.invalidateQueries({ queryKey: authKeys.sessions() }),
      ]),
  });
};

export const useRefreshMfaStatus = () => {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: mfaKeys.status() });
};

export const useForgetMfaSecretsOnUnmount = () => {
  const client = useQueryClient();
  useEffect(
    () => () => {
      const cache = client.getMutationCache();
      for (const mutation of cache.findAll({ mutationKey: mfaKeys.secrets() })) {
        cache.remove(mutation);
      }
    },
    [client],
  );
};
