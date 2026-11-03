import * as contract from "@motionile/api-contract";

import {
  idempotencyKeySchema,
  jobIdSchema,
  publicationIdSchema,
} from "@/features/publish-composer/schemas/composer.schema";
import type {
  CreateRequest,
  GenerateTextInput,
  UpdateRequest,
} from "@/features/publish-composer/types/composer.types";
import { apiClient } from "@/lib/api/client";

export const IDEMPOTENCY_HEADER = "Idempotency-Key";

const publicationPath = (publicationId: string): string =>
  `/v1/publications/${publicationIdSchema.parse(publicationId)}`;

export const listPlatforms = async () =>
  contract.zPublishingListPlatformsResponse.parse(
    (await apiClient.get<unknown>("/v1/publishing/platforms", { authenticated: true })).data,
  );

export const createPublication = async (request: CreateRequest) =>
  contract.zPublicationsCreatePublicationResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/publications",
        contract.zPublicationsCreatePublicationBody.parse(request),
        { authenticated: true },
      )
    ).data,
  );

export const updatePublication = async (publicationId: string, request: UpdateRequest) =>
  contract.zPublicationsUpdatePublicationResponse.parse(
    (
      await apiClient.patch<unknown>(
        publicationPath(publicationId),
        contract.zPublicationsUpdatePublicationBody.parse(request),
        { authenticated: true },
      )
    ).data,
  );

export const validatePublication = async (publicationId: string) =>
  contract.zPublicationsValidatePublicationResponse.parse(
    (
      await apiClient.post<unknown>(`${publicationPath(publicationId)}/validate`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const estimatePublication = async (publicationId: string) =>
  contract.zPublicationsEstimatePublicationResponse.parse(
    (
      await apiClient.get<unknown>(`${publicationPath(publicationId)}/estimate`, {
        authenticated: true,
      })
    ).data,
  );

export const publishPublication = async (input: {
  publicationId: string;
  idempotencyKey: string;
}) =>
  contract.zPublicationsPublishPublicationResponse.parse(
    (
      await apiClient.post<unknown>(`${publicationPath(input.publicationId)}/publish`, undefined, {
        authenticated: true,
        headers: { [IDEMPOTENCY_HEADER]: idempotencyKeySchema.parse(input.idempotencyKey) },
      })
    ).data,
  );

const generationBody = (input: GenerateTextInput) => ({
  jobId: jobIdSchema.parse(input.jobId),
  platform: input.platform,
  ...(input.instructions === null ? {} : { instructions: input.instructions }),
});

export const generateCaption = async (input: GenerateTextInput) =>
  contract.zPublishingGenerateCaptionResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/publishing/captions",
        contract.zPublishingGenerateCaptionBody.parse(generationBody(input)),
        { authenticated: true },
      )
    ).data,
  );

export const generateArticle = async (input: GenerateTextInput) =>
  contract.zPublishingGenerateArticleResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/publishing/articles",
        contract.zPublishingGenerateArticleBody.parse(generationBody(input)),
        { authenticated: true },
      )
    ).data,
  );

export const renderArticle = async (markdown: string) =>
  contract.zPublishingRenderArticleResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/publishing/articles/render",
        contract.zPublishingRenderArticleBody.parse({ markdown }),
        { authenticated: true },
      )
    ).data,
  );
