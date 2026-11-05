"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  createApiKey,
  listApiKeys,
  listGrants,
  revokeApiKey,
  revokeGrant,
  updateGrantLimit,
} from "@/features/integrations/api/integrations.api";
import { integrationsKeys } from "@/features/integrations/query-keys";
import {
  DEFAULT_DAILY_CREDIT_LIMIT,
  DEFAULT_MAX_DAILY_CREDIT_LIMIT,
  settingNumber,
} from "@/features/integrations/schemas/integrations.schema";
import type {
  ApiKeyCreateInput,
  GrantLimitInput,
} from "@/features/integrations/types/integrations.types";
import { usePublicSettings } from "@/features/platform/hooks/use-flags";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const useGrants = () =>
  useCursorList(integrationsKeys.grants(), (cursor) => listGrants(cursor));

export const useApiKeys = () =>
  useCursorList(integrationsKeys.apiKeys(), (cursor) => listApiKeys(cursor));

export const useUpdateGrantLimit = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ grantId, dailyCreditLimit }: GrantLimitInput) =>
      updateGrantLimit(grantId, dailyCreditLimit),
    onSuccess: () => client.invalidateQueries({ queryKey: integrationsKeys.grants() }),
  });
};

export const useRevokeGrant = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (grantId: string) => revokeGrant(grantId),
    onSuccess: () => client.invalidateQueries({ queryKey: integrationsKeys.grants() }),
  });
};

export const useCreateApiKey = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: ApiKeyCreateInput) => createApiKey(input),
    gcTime: 0,
    onSuccess: () => client.invalidateQueries({ queryKey: integrationsKeys.apiKeys() }),
  });
};

export const useRevokeApiKey = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (keyId: string) => revokeApiKey(keyId),
    onSuccess: () => client.invalidateQueries({ queryKey: integrationsKeys.apiKeys() }),
  });
};

export const useDailyLimitBounds = () => {
  const settings = usePublicSettings();
  const values = settings.data?.settings ?? {};
  return {
    defaultLimit: settingNumber(
      values["integrations.default_daily_credit_limit"],
      DEFAULT_DAILY_CREDIT_LIMIT,
    ),
    maximum: settingNumber(
      values["integrations.max_daily_credit_limit"],
      DEFAULT_MAX_DAILY_CREDIT_LIMIT,
    ),
  };
};
