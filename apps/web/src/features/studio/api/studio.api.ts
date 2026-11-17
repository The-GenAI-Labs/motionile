import * as contract from "@motionile/api-contract";
import { z } from "zod";

import type { PublicOp } from "@/features/studio/lib/ops";
import {
  EXPORTS_PAGE_SIZE,
  PROJECTS_PAGE_SIZE,
  REVISIONS_PAGE_SIZE,
} from "@/features/studio/schemas/studio.schema";
import type {
  CreateProjectInput,
  ExportResolution,
  UploadProgressHandler,
} from "@/features/studio/types/studio.types";
import { apiClient } from "@/lib/api/client";

export const IDEMPOTENCY_HEADER = "Idempotency-Key";
export const STUDIO_UPLOAD_TIMEOUT_MS = 600_000;

const BASE = "/v1/studio";

const idempotencyKeySchema = z.string().regex(/^[\x21-\x7E]{1,255}$/);
const uuid = (value: string): string => z.uuid().parse(value);
const projectPath = (projectId: string): string => `${BASE}/projects/${uuid(projectId)}`;
const exportPath = (exportId: string): string => `${BASE}/exports/${uuid(exportId)}`;

export const listProjects = async (cursor?: string) =>
  contract.zStudioListProjectsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/projects`, {
        authenticated: true,
        params: contract.zStudioListProjectsQuery.parse({ cursor, limit: PROJECTS_PAGE_SIZE }),
      })
    ).data,
  );

export const createProject = async (input: CreateProjectInput) =>
  contract.zStudioCreateProjectResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/projects`,
        contract.zStudioCreateProjectBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const getProject = async (projectId: string) =>
  contract.zStudioGetProjectResponse.parse(
    (await apiClient.get<unknown>(projectPath(projectId), { authenticated: true })).data,
  );

export const renameProject = async (projectId: string, name: string, baseVersion: number) =>
  contract.zStudioRenameProjectResponse.parse(
    (
      await apiClient.patch<unknown>(
        projectPath(projectId),
        contract.zStudioRenameProjectBody.parse({ name, baseVersion }),
        { authenticated: true },
      )
    ).data,
  );

export const deleteProject = async (projectId: string): Promise<void> => {
  await apiClient.delete(projectPath(projectId), { authenticated: true });
};

export const listRevisions = async (projectId: string, cursor?: string) =>
  contract.zStudioListRevisionsResponse.parse(
    (
      await apiClient.get<unknown>(`${projectPath(projectId)}/revisions`, {
        authenticated: true,
        params: contract.zStudioListRevisionsQuery.parse({ cursor, limit: REVISIONS_PAGE_SIZE }),
      })
    ).data,
  );

export const createRevision = async (
  projectId: string,
  baseVersion: number,
  ops: readonly PublicOp[],
  summary: string,
) =>
  contract.zStudioCreateRevisionResponse.parse(
    (
      await apiClient.post<unknown>(
        `${projectPath(projectId)}/revisions`,
        contract.zStudioCreateRevisionBody.parse({ baseVersion, ops, summary }),
        { authenticated: true },
      )
    ).data,
  );

export const undoRevision = async (projectId: string, baseVersion: number) =>
  contract.zStudioUndoRevisionResponse.parse(
    (
      await apiClient.post<unknown>(
        `${projectPath(projectId)}/undo`,
        contract.zStudioUndoRevisionBody.parse({ baseVersion }),
        { authenticated: true },
      )
    ).data,
  );

export const redoRevision = async (projectId: string, baseVersion: number) =>
  contract.zStudioRedoRevisionResponse.parse(
    (
      await apiClient.post<unknown>(
        `${projectPath(projectId)}/redo`,
        contract.zStudioRedoRevisionBody.parse({ baseVersion }),
        { authenticated: true },
      )
    ).data,
  );

export const restoreRevision = async (projectId: string, baseVersion: number, number: number) =>
  contract.zStudioRestoreRevisionResponse.parse(
    (
      await apiClient.post<unknown>(
        `${projectPath(projectId)}/restore`,
        contract.zStudioRestoreRevisionBody.parse({ baseVersion, number }),
        { authenticated: true },
      )
    ).data,
  );

export const listAssets = async (projectId: string) =>
  contract.zStudioListAssetsResponse.parse(
    (await apiClient.get<unknown>(`${projectPath(projectId)}/assets`, { authenticated: true }))
      .data,
  );

export const importJob = async (projectId: string, jobId: string) =>
  contract.zStudioImportJobResponse.parse(
    (
      await apiClient.post<unknown>(
        `${projectPath(projectId)}/assets/imports`,
        contract.zStudioImportJobBody.parse({ jobId }),
        { authenticated: true },
      )
    ).data,
  );

export const uploadAsset = async (
  projectId: string,
  file: File,
  onProgress?: UploadProgressHandler,
) => {
  const body = new FormData();
  body.set("file", file);
  return contract.zStudioUploadAssetResponse.parse(
    (
      await apiClient.put<unknown>(`${projectPath(projectId)}/assets/uploads`, body, {
        authenticated: true,
        timeout: STUDIO_UPLOAD_TIMEOUT_MS,
        headers: { "Content-Type": "multipart/form-data" },
        onUploadProgress: (event) => {
          if (onProgress !== undefined && event.total !== undefined && event.total > 0) {
            onProgress({ loaded: event.loaded, total: event.total });
          }
        },
      })
    ).data,
  );
};

export const deleteAsset = async (projectId: string, assetId: string): Promise<void> => {
  await apiClient.delete(`${projectPath(projectId)}/assets/${uuid(assetId)}`, {
    authenticated: true,
  });
};

export const estimateExport = async (projectId: string, resolution: ExportResolution) =>
  contract.zStudioEstimateExportResponse.parse(
    (
      await apiClient.post<unknown>(
        `${projectPath(projectId)}/exports/estimate`,
        contract.zStudioEstimateExportBody.parse({ resolution }),
        { authenticated: true },
      )
    ).data,
  );

export const createExport = async (
  projectId: string,
  resolution: ExportResolution,
  baseVersion: number,
  idempotencyKey: string,
) =>
  contract.zStudioCreateExportResponse.parse(
    (
      await apiClient.post<unknown>(
        `${projectPath(projectId)}/exports`,
        contract.zStudioCreateExportBody.parse({ resolution, baseVersion }),
        {
          authenticated: true,
          headers: { [IDEMPOTENCY_HEADER]: idempotencyKeySchema.parse(idempotencyKey) },
        },
      )
    ).data,
  );

export const listExports = async (projectId: string, cursor?: string) =>
  contract.zStudioListExportsResponse.parse(
    (
      await apiClient.get<unknown>(`${projectPath(projectId)}/exports`, {
        authenticated: true,
        params: contract.zStudioListExportsQuery.parse({ cursor, limit: EXPORTS_PAGE_SIZE }),
      })
    ).data,
  );

export const getExport = async (exportId: string) =>
  contract.zStudioGetExportResponse.parse(
    (await apiClient.get<unknown>(exportPath(exportId), { authenticated: true })).data,
  );

export const cancelExport = async (exportId: string) =>
  contract.zStudioCancelExportResponse.parse(
    (
      await apiClient.post<unknown>(`${exportPath(exportId)}/cancel`, undefined, {
        authenticated: true,
      })
    ).data,
  );
