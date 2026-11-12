import * as contract from "@motionile/api-contract";
import { z } from "zod";

import { TAG_SEPARATOR } from "@/features/admin-runtime-assets/schemas/admin-runtime-assets.schema";
import type {
  RuntimeAssetFilters,
  RuntimeAssetUpdateInput,
  RuntimeAssetUploadInput,
} from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";
import { apiClient } from "@/lib/api/client";

export const RUNTIME_ASSET_PAGE_SIZE = 25;
export const RUNTIME_ASSET_UPLOAD_TIMEOUT_MS = 180_000;

const BASE = "/v1/admin/runtime-assets";

const pathId = (value: string): string => z.uuid().parse(value);

const uploadMetadataSchema = contract.zBodyAdminRuntimeAssetsUploadRuntimeAsset.omit({
  file: true,
  preview: true,
});

export const listRuntimeAssets = async (filters: RuntimeAssetFilters, cursor?: string) =>
  contract.zAdminRuntimeAssetsListRuntimeAssetsResponse.parse(
    (
      await apiClient.get<unknown>(BASE, {
        authenticated: true,
        params: contract.zAdminRuntimeAssetsListRuntimeAssetsQuery.parse({
          ...filters,
          cursor,
          limit: RUNTIME_ASSET_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const uploadRuntimeAsset = async ({ file, preview, metadata }: RuntimeAssetUploadInput) => {
  const parsed = uploadMetadataSchema.parse({
    ...metadata,
    tags: metadata.tags.join(TAG_SEPARATOR),
  });
  const body = new FormData();
  body.set("file", file);
  if (preview !== undefined) {
    body.set("preview", preview);
  }
  body.set("kind", parsed.kind);
  body.set("slug", parsed.slug);
  body.set("title", parsed.title);
  body.set("description", parsed.description);
  body.set("licence", parsed.licence);
  body.set("licenceUrl", parsed.licenceUrl);
  body.set("sourceUrl", parsed.sourceUrl);
  body.set("author", parsed.author);
  body.set("attributionRequired", String(parsed.attributionRequired));
  if (parsed.tags !== undefined && parsed.tags !== "") {
    body.set("tags", parsed.tags);
  }
  return contract.zAdminRuntimeAssetsUploadRuntimeAssetResponse.parse(
    (
      await apiClient.post<unknown>(BASE, body, {
        authenticated: true,
        timeout: RUNTIME_ASSET_UPLOAD_TIMEOUT_MS,
        headers: { "Content-Type": "multipart/form-data" },
      })
    ).data,
  );
};

export const updateRuntimeAsset = async (assetId: string, input: RuntimeAssetUpdateInput) =>
  contract.zAdminRuntimeAssetsUpdateRuntimeAssetResponse.parse(
    (
      await apiClient.patch<unknown>(
        `${BASE}/${pathId(assetId)}`,
        contract.zAdminRuntimeAssetsUpdateRuntimeAssetBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const enableRuntimeAsset = async (assetId: string) =>
  contract.zAdminRuntimeAssetsEnableRuntimeAssetResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/${pathId(assetId)}/enable`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const disableRuntimeAsset = async (assetId: string) =>
  contract.zAdminRuntimeAssetsDisableRuntimeAssetResponse.parse(
    (
      await apiClient.post<unknown>(`${BASE}/${pathId(assetId)}/disable`, undefined, {
        authenticated: true,
      })
    ).data,
  );
