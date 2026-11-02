import * as contract from "@motionile/api-contract";
import { z } from "zod";

import {
  addUrlRequestSchema,
  PREVIEW_PAGE_SIZE,
  SOURCES_PAGE_SIZE,
  uploadMetadataSchema,
} from "@/features/knowledge/schemas/knowledge.schema";
import type {
  UploadInput,
  UploadProgressHandler,
} from "@/features/knowledge/types/knowledge.types";
import { apiClient } from "@/lib/api/client";

export const KNOWLEDGE_UPLOAD_TIMEOUT_MS = 180_000;

const BASE = "/v1/knowledge/sources";

const pathId = (value: string): string => z.uuid().parse(value);

export const listSources = async (cursor?: string) =>
  contract.zKnowledgeListSourcesResponse.parse(
    (
      await apiClient.get<unknown>(BASE, {
        authenticated: true,
        params: contract.zKnowledgeListSourcesQuery.parse({ cursor, limit: SOURCES_PAGE_SIZE }),
      })
    ).data,
  );

export const addUrlSource = async (url: string) =>
  contract.zKnowledgeAddUrlSourceResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/urls`, addUrlRequestSchema.parse({ url }), {
        authenticated: true,
      })
    ).data,
  );

export const uploadDocumentSource = async (
  { file, title }: UploadInput,
  onProgress?: UploadProgressHandler,
) => {
  const metadata = uploadMetadataSchema.parse(title ? { title } : {});
  const body = new FormData();
  body.set("file", file);
  if (metadata.title) {
    body.set("title", metadata.title);
  }
  return contract.zKnowledgeUploadDocumentSourceResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/uploads`, body, {
        authenticated: true,
        timeout: KNOWLEDGE_UPLOAD_TIMEOUT_MS,
        headers: { "Content-Type": "multipart/form-data" },
        onUploadProgress: (event) => {
          if (onProgress !== undefined && event.total !== undefined && event.total > 0) {
            onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)));
          }
        },
      })
    ).data,
  );
};

export const previewSource = async (sourceId: string, offset: number) =>
  contract.zKnowledgePreviewSourceResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/${pathId(sourceId)}/preview`, {
        authenticated: true,
        params: contract.zKnowledgePreviewSourceQuery.parse({
          offset,
          limit: PREVIEW_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const refreshSource = async (sourceId: string) =>
  contract.zKnowledgeRefreshSourceResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/${pathId(sourceId)}/refresh`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const deleteSource = async (sourceId: string): Promise<void> => {
  await apiClient.delete(`${BASE}/${pathId(sourceId)}`, { authenticated: true });
};
