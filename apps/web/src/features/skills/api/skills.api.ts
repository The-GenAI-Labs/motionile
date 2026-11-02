import * as contract from "@motionile/api-contract";
import { AxiosHeaders } from "axios";
import { z } from "zod";

import { SKILLS_PAGE_SIZE } from "@/features/skills/schemas/skills.schema";
import type {
  ExportedSkill,
  ImportInput,
  SkillDraft,
  SkillFilters,
  TryRequest,
} from "@/features/skills/types/skills.types";
import { apiClient } from "@/lib/api/client";

export const SKILL_UPLOAD_TIMEOUT_MS = 120_000;
export const SKILL_EXPORT_TIMEOUT_MS = 60_000;
export const ZIP_MEDIA_TYPE = "application/zip";

const BASE = "/v1/skills";

const pathId = (value: string): string => z.uuid().parse(value);

const archiveBody = (file: File): FormData => {
  const body = new FormData();
  body.set("file", file);
  return body;
};

const multipartConfig = (signal?: AbortSignal, onProgress?: (fraction: number) => void) => ({
  authenticated: true,
  timeout: SKILL_UPLOAD_TIMEOUT_MS,
  headers: { "Content-Type": "multipart/form-data" },
  ...(signal === undefined ? {} : { signal }),
  ...(onProgress === undefined
    ? {}
    : {
        onUploadProgress: (event: { loaded: number; total?: number }) => {
          if (event.total !== undefined && event.total > 0) {
            onProgress(Math.min(1, event.loaded / event.total));
          }
        },
      }),
});

export const listSkills = async (filters: SkillFilters, cursor?: string) =>
  contract.zSkillsListSkillsResponse.parse(
    (
      await apiClient.get<unknown>(BASE, {
        authenticated: true,
        params: contract.zSkillsListSkillsQuery.parse({
          ...filters,
          cursor,
          limit: SKILLS_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const getSkill = async (skillId: string) =>
  contract.zSkillsGetSkillResponse.parse(
    (await apiClient.get<unknown>(`${BASE}/${pathId(skillId)}`, { authenticated: true })).data,
  );

export const createSkill = async (draft: SkillDraft) =>
  contract.zSkillsCreateSkillResponse.parse(
    (
      await apiClient.post<unknown>(BASE, contract.zSkillsCreateSkillBody.parse(draft), {
        authenticated: true,
      })
    ).data,
  );

export const updateSkill = async (skillId: string, draft: SkillDraft) =>
  contract.zSkillsUpdateSkillResponse.parse(
    (
      await apiClient.put<unknown>(
        `${BASE}/${pathId(skillId)}`,
        contract.zSkillsUpdateSkillBody.parse(draft),
        { authenticated: true },
      )
    ).data,
  );

export const enableSkill = async (skillId: string) =>
  contract.zSkillsEnableSkillResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/${pathId(skillId)}/enable`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const disableSkill = async (skillId: string) =>
  contract.zSkillsDisableSkillResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/${pathId(skillId)}/disable`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const deleteSkill = async (skillId: string): Promise<void> => {
  await apiClient.delete(`${BASE}/${pathId(skillId)}`, { authenticated: true });
};

export const rollbackSkill = async (skillId: string, version: number) =>
  contract.zSkillsRollbackSkillResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/${pathId(skillId)}/rollback`,
        contract.zSkillsRollbackSkillBody.parse({ version }),
        { authenticated: true },
      )
    ).data,
  );

export const listSkillVersions = async (skillId: string) =>
  contract.zSkillsListSkillVersionsResponse.parse(
    (await apiClient.get<unknown>(`${BASE}/${pathId(skillId)}/versions`, { authenticated: true }))
      .data,
  );

export const getSkillVersion = async (skillId: string, number: number) =>
  contract.zSkillsGetSkillVersionResponse.parse(
    (
      await apiClient.get<unknown>(
        `${BASE}/${pathId(skillId)}/versions/${String(z.int().parse(number))}`,
        { authenticated: true },
      )
    ).data,
  );

export const validateSkillDraft = async (draft: SkillDraft) =>
  contract.zSkillsValidateSkillDraftResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/validate/draft`,
        contract.zSkillsValidateSkillDraftBody.parse(draft),
        { authenticated: true },
      )
    ).data,
  );

export const validateSkillArchive = async ({ file, signal, onProgress }: ImportInput) =>
  contract.zSkillsValidateSkillArchiveResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/validate`,
        archiveBody(file),
        multipartConfig(signal, onProgress),
      )
    ).data,
  );

export const importSkill = async ({ file, signal, onProgress }: ImportInput) =>
  contract.zSkillsImportSkillResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/import`,
        archiveBody(file),
        multipartConfig(signal, onProgress),
      )
    ).data,
  );

const isArrayBuffer = (value: unknown): value is ArrayBuffer =>
  Object.prototype.toString.call(value) === "[object ArrayBuffer]";

const parseJsonOrText = (text: string): unknown => {
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
};

export const decodeExportResponse = (data: unknown, headers: unknown): unknown => {
  if (!isArrayBuffer(data)) {
    return data;
  }
  const contentType = headers instanceof AxiosHeaders ? headers.get("content-type") : undefined;
  if (typeof contentType === "string" && contentType.includes("json")) {
    return parseJsonOrText(new TextDecoder().decode(data));
  }
  return data;
};

export const exportSkill = async (
  skillId: string,
  slug: string,
  version?: number,
): Promise<ExportedSkill> => {
  const response = await apiClient.get<unknown>(`${BASE}/${pathId(skillId)}/export`, {
    authenticated: true,
    timeout: SKILL_EXPORT_TIMEOUT_MS,
    responseType: "arraybuffer",
    transformResponse: [decodeExportResponse],
    params: contract.zSkillsExportSkillQuery.parse({ version }),
  });
  if (!isArrayBuffer(response.data)) {
    throw new TypeError("The export did not return an archive.");
  }
  return {
    filename: `${z.string().min(1).max(64).parse(slug)}.zip`,
    blob: new Blob([response.data], { type: ZIP_MEDIA_TYPE }),
  };
};

export const IDEMPOTENCY_HEADER = "Idempotency-Key";

export const trySkill = async (
  skillId: string,
  input: { request: TryRequest; idempotencyKey: string },
) =>
  contract.zSkillsTrySkillResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/${pathId(skillId)}/try`,
        contract.zSkillsTrySkillBody.parse(input.request),
        {
          authenticated: true,
          headers: {
            [IDEMPOTENCY_HEADER]: z
              .string()
              .regex(/^[!-~]{1,255}$/)
              .parse(input.idempotencyKey),
          },
        },
      )
    ).data,
  );
