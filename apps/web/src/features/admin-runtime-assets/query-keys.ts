import type { RuntimeAssetFilters } from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";

export const adminRuntimeAssetKeys = {
  all: ["admin-runtime-assets"] as const,
  assets: () => [...adminRuntimeAssetKeys.all, "assets"] as const,
  assetList: (filters: RuntimeAssetFilters) =>
    [...adminRuntimeAssetKeys.assets(), "list", filters] as const,
};
