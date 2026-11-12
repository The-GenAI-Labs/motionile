import * as contract from "@motionile/api-contract";

import type { FontUpdate } from "@/features/admin-brand-fonts/types/admin-brand-fonts.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/admin/brand/fonts";

export const listFontLibrary = async () =>
  contract.zAdminBrandListFontLibraryResponse.parse(
    (await apiClient.get<unknown>(BASE, { authenticated: true })).data,
  );

export const updateFontLibraryEntry = async (key: string, update: FontUpdate) => {
  const path = contract.zAdminBrandUpdateFontLibraryEntryPath.parse({ key });
  return contract.zAdminBrandUpdateFontLibraryEntryResponse.parse(
    (
      await apiClient.patch<unknown>(
        `${BASE}/${path.key}`,
        contract.zAdminBrandUpdateFontLibraryEntryBody.parse(update),
        { authenticated: true },
      )
    ).data,
  );
};
