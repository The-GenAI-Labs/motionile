"use client";

import { parseAsBoolean, parseAsStringLiteral, useQueryStates } from "nuqs";

import { RUNTIME_ASSET_KINDS } from "@/features/admin-runtime-assets/schemas/admin-runtime-assets.schema";
import type { RuntimeAssetFilters } from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";

export const runtimeAssetFilterParsers = {
  kind: parseAsStringLiteral(RUNTIME_ASSET_KINDS),
  enabled: parseAsBoolean,
};

export const useRuntimeAssetFilterState = () =>
  useQueryStates(runtimeAssetFilterParsers, { history: "replace" });

type RuntimeAssetFilterState = ReturnType<typeof useRuntimeAssetFilterState>[0];

export const toRuntimeAssetFilters = (state: RuntimeAssetFilterState): RuntimeAssetFilters => ({
  ...(state.kind === null ? {} : { kind: state.kind }),
  ...(state.enabled === null ? {} : { enabled: state.enabled }),
});
