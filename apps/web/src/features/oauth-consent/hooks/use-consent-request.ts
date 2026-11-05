"use client";

import { useMutation, useQuery } from "@tanstack/react-query";

import {
  approveConsentRequest,
  denyConsentRequest,
  readConsentRequest,
} from "@/features/oauth-consent/api/oauth-consent.api";
import { oauthConsentKeys } from "@/features/oauth-consent/query-keys";
import type { ConsentApproval } from "@/features/oauth-consent/types/oauth-consent.types";

export const useConsentRequest = (requestId: string) =>
  useQuery({
    queryKey: oauthConsentKeys.request(requestId),
    queryFn: () => readConsentRequest(requestId),
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
  });

export const useApproveConsent = (requestId: string) =>
  useMutation({
    mutationFn: (approval: ConsentApproval) => approveConsentRequest(requestId, approval),
  });

export const useDenyConsent = (requestId: string) =>
  useMutation({ mutationFn: () => denyConsentRequest(requestId) });
