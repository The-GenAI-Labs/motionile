"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { authKeys } from "@/features/auth/query-keys";
import { acceptConsents, readConsents } from "@/features/consents/api/consents.api";
import { consentKeys } from "@/features/consents/query-keys";
import { legalVersionsFromSettings } from "@/features/consents/schemas/consents.schema";
import type { ConsentAcceptance } from "@/features/consents/types/consents.types";
import { usePublicSettings } from "@/features/platform/hooks/use-flags";
import { userKeys } from "@/features/users/query-keys";

export const useConsentStatus = (enabled: boolean) =>
  useQuery({ queryKey: consentKeys.status(), queryFn: readConsents, enabled });

export const useAcceptConsents = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (acceptance: ConsentAcceptance) => acceptConsents(acceptance),
    onSuccess: (status) => {
      client.setQueryData(consentKeys.status(), status);
      return Promise.all([
        client.invalidateQueries({ queryKey: authKeys.me() }),
        client.invalidateQueries({ queryKey: userKeys.profile() }),
      ]);
    },
  });
};

export const useLegalVersions = () => {
  const settings = usePublicSettings();
  return {
    versions: legalVersionsFromSettings(settings.data?.settings),
    isReady: !settings.isPending,
    refetch: settings.refetch,
  };
};
