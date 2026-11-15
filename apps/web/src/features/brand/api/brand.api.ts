import * as contract from "@motionile/api-contract";
import { z } from "zod";

import type {
  BrandProfileCreateInput,
  BrandProfileUpdateInput,
  PronunciationPreviewInput,
} from "@/features/brand/types/brand.types";
import { ApiError } from "@/lib/api/api-error";
import { apiClient } from "@/lib/api/client";

export const BRAND_PROFILES_PAGE_SIZE = 20;
export const LOGO_UPLOAD_TIMEOUT_MS = 120_000;

const BASE = "/v1/brand-profiles";

const profilePath = (profileId: string): string => `${BASE}/${z.uuid().parse(profileId)}`;

export const listBrandProfiles = async (cursor?: string) =>
  contract.zBrandListBrandProfilesResponse.parse(
    (
      await apiClient.get<unknown>(BASE, {
        authenticated: true,
        params: contract.zBrandListBrandProfilesQuery.parse({
          cursor,
          limit: BRAND_PROFILES_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const getBrandProfile = async (profileId: string) =>
  contract.zBrandGetBrandProfileResponse.parse(
    (await apiClient.get<unknown>(profilePath(profileId), { authenticated: true })).data,
  );

export const createBrandProfile = async (input: BrandProfileCreateInput) =>
  contract.zBrandCreateBrandProfileResponse.parse(
    (
      await apiClient.post<unknown>(BASE, contract.zBrandCreateBrandProfileBody.parse(input), {
        authenticated: true,
      })
    ).data,
  );

export const updateBrandProfile = async (profileId: string, input: BrandProfileUpdateInput) =>
  contract.zBrandUpdateBrandProfileResponse.parse(
    (
      await apiClient.patch<unknown>(
        profilePath(profileId),
        contract.zBrandUpdateBrandProfileBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const deleteBrandProfile = async (profileId: string): Promise<void> => {
  await apiClient.delete(profilePath(profileId), { authenticated: true });
};

export const setDefaultBrandProfile = async (profileId: string) =>
  contract.zBrandSetDefaultBrandProfileResponse.parse(
    (
      await apiClient.post<unknown>(`${profilePath(profileId)}/default`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const uploadBrandLogo = async (profileId: string, file: File) => {
  const body = new FormData();
  body.set("file", file);
  return contract.zBrandUploadBrandLogoResponse.parse(
    (
      await apiClient.put<unknown>(`${profilePath(profileId)}/logo`, body, {
        authenticated: true,
        timeout: LOGO_UPLOAD_TIMEOUT_MS,
        headers: { "Content-Type": "multipart/form-data" },
      })
    ).data,
  );
};

export const deleteBrandLogo = async (profileId: string) =>
  contract.zBrandDeleteBrandLogoResponse.parse(
    (await apiClient.delete<unknown>(`${profilePath(profileId)}/logo`, { authenticated: true }))
      .data,
  );

export const suggestBrandPalette = async (profileId: string) =>
  contract.zBrandSuggestBrandPaletteResponse.parse(
    (
      await apiClient.post<unknown>(`${profilePath(profileId)}/palette-suggestion`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const previewBrandPronunciation = async (input: PronunciationPreviewInput) =>
  contract.zBrandPreviewBrandPronunciationResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/pronunciations/preview`,
        contract.zBrandPreviewBrandPronunciationBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const BRAND_PREVIEW_NOT_FOUND = "brand_preview_not_found";

export const requestBrandPreview = async (profileId: string) =>
  contract.zBrandRequestBrandPreviewResponse.parse(
    (
      await apiClient.post<unknown>(`${profilePath(profileId)}/preview`, undefined, {
        authenticated: true,
      })
    ).data,
  );

export const getBrandPreview = async (profileId: string) => {
  try {
    return contract.zBrandGetBrandPreviewResponse.parse(
      (await apiClient.get<unknown>(`${profilePath(profileId)}/preview`, { authenticated: true }))
        .data,
    );
  } catch (error) {
    if (ApiError.from(error).code === BRAND_PREVIEW_NOT_FOUND) {
      return null;
    }
    throw error;
  }
};

export const listBrandFonts = async () =>
  contract.zBrandListBrandFontsResponse.parse(
    (await apiClient.get<unknown>("/v1/brand/fonts", { authenticated: true })).data,
  );
