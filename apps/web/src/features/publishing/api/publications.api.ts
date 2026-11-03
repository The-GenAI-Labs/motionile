import * as contract from "@motionile/api-contract";

import { idempotencyKeySchema } from "@/features/billing/schemas/billing.schema";
import {
  publicationIdSchema,
  PUBLICATIONS_PAGE_SIZE,
  targetIdSchema,
} from "@/features/publishing/schemas/publication.schema";
import type {
  PublicationFilters,
  ResolveActionInput,
  TargetActionInput,
} from "@/features/publishing/types/publication.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/publications";
const IDEMPOTENCY_HEADER = "Idempotency-Key";

const publicationPath = (publicationId: string): string =>
  `${BASE}/${publicationIdSchema.parse(publicationId)}`;

const targetPath = (input: TargetActionInput): string =>
  `${publicationPath(input.publicationId)}/targets/${targetIdSchema.parse(input.targetId)}`;

const idempotencyHeaders = (key: string) => ({
  [IDEMPOTENCY_HEADER]: idempotencyKeySchema.parse(key),
});

export const listPublications = async (filters: PublicationFilters, cursor?: string) =>
  contract.zPublicationsListPublicationsResponse.parse(
    (
      await apiClient.get<unknown>(BASE, {
        authenticated: true,
        params: contract.zPublicationsListPublicationsQuery.parse({
          ...filters,
          cursor,
          limit: PUBLICATIONS_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const getPublication = async (publicationId: string) =>
  contract.zPublicationsGetPublicationResponse.parse(
    (await apiClient.get<unknown>(publicationPath(publicationId), { authenticated: true })).data,
  );

export const cancelPublication = async (publicationId: string) =>
  contract.zPublicationsCancelPublicationResponse.parse(
    (
      await apiClient.post<unknown>(`${publicationPath(publicationId)}/cancel`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const retryTarget = async (input: TargetActionInput) =>
  contract.zPublicationsRetryPublicationTargetResponse.parse(
    (
      await apiClient.post<unknown>(`${targetPath(input)}/retry`, undefined, {
        authenticated: true,
        headers: idempotencyHeaders(input.idempotencyKey),
      })
    ).data,
  );

export const resolveTarget = async (input: ResolveActionInput) =>
  contract.zPublicationsResolvePublicationTargetResponse.parse(
    (
      await apiClient.post<unknown>(
        `${targetPath(input)}/resolve`,
        contract.zPublicationsResolvePublicationTargetBody.parse(input.request),
        { authenticated: true, headers: idempotencyHeaders(input.idempotencyKey) },
      )
    ).data,
  );
