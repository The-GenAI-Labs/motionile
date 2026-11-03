import * as contract from "@motionile/api-contract";

import {
  accountIdSchema,
  ACCOUNTS_PAGE_SIZE,
  authorizationUrlSchema,
  platformSchema,
  selectionIdSchema,
} from "@/features/publishing/schemas/publishing.schema";
import type {
  AccountListFilters,
  KeyConnectInput,
  OAuthStartInput,
  SelectionChoiceInput,
} from "@/features/publishing/types/publishing.types";
import { ApiError } from "@/lib/api/api-error";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/publishing";

export const listAccounts = async (filters: AccountListFilters, cursor?: string) =>
  contract.zPublishingListAccountsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/accounts`, {
        authenticated: true,
        params: contract.zPublishingListAccountsQuery.parse({
          ...filters,
          cursor,
          limit: ACCOUNTS_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const connectWithKey = async (input: KeyConnectInput) =>
  contract.zPublishingConnectAccountWithKeyResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/accounts`,
        contract.zPublishingConnectAccountWithKeyBody.parse({
          platform: input.platform,
          credentials: input.credentials,
        }),
        { authenticated: true },
      )
    ).data,
  );

export const validateAccount = async (accountId: string) =>
  contract.zPublishingValidateAccountResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/accounts/${accountIdSchema.parse(accountId)}/validate`,
        undefined,
        {
          authenticated: true,
        },
      )
    ).data,
  );

export const readAccountLimits = async (accountId: string) =>
  contract.zPublishingReadAccountLimitsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/accounts/${accountIdSchema.parse(accountId)}/limits`, {
        authenticated: true,
      })
    ).data,
  );

export const disconnectAccount = async (accountId: string): Promise<void> => {
  await apiClient.delete(`${BASE}/accounts/${accountIdSchema.parse(accountId)}`, {
    authenticated: true,
  });
};

export const startOAuth = async (input: OAuthStartInput): Promise<string> => {
  const platform = platformSchema.parse(input.platform);
  const view = contract.zPublishingStartOauthConnectionResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/oauth/${platform}/start`,
        contract.zPublishingStartOauthConnectionBody.parse({ variant: input.variant }),
        { authenticated: true },
      )
    ).data,
  );
  const address = authorizationUrlSchema.safeParse(view.authorizationUrl);
  if (!address.success) {
    throw new ApiError({
      kind: "unknown",
      status: null,
      code: "authorization_url_invalid",
      title: "Unsafe authorization address",
      detail: null,
    });
  }
  return address.data;
};

export const getSelection = async (selectionId: string) =>
  contract.zPublishingGetConnectionSelectionResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/selections/${selectionIdSchema.parse(selectionId)}`, {
        authenticated: true,
      })
    ).data,
  );

export const chooseSelection = async (input: SelectionChoiceInput) =>
  contract.zPublishingChooseConnectionAccountsResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/selections/${selectionIdSchema.parse(input.selectionId)}`,
        contract.zPublishingChooseConnectionAccountsBody.parse({
          externalAccountIds: input.externalAccountIds,
        }),
        { authenticated: true },
      )
    ).data,
  );
