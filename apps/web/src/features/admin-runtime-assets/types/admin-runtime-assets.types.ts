import type { zRuntimeAssetKind, zRuntimeAssetView } from "@motionile/api-contract";
import type { z } from "zod";

export type RuntimeAsset = z.output<typeof zRuntimeAssetView>;

export type RuntimeAssetKind = z.output<typeof zRuntimeAssetKind>;

export interface RuntimeAssetFilters {
  kind?: RuntimeAssetKind;
  enabled?: boolean;
}

export interface RuntimeAssetUploadMetadata {
  kind: RuntimeAssetKind;
  slug: string;
  title: string;
  description: string;
  tags: string[];
  licence: string;
  licenceUrl: string;
  sourceUrl: string;
  author: string;
  attributionRequired: boolean;
}

export interface RuntimeAssetUploadInput {
  file: File;
  preview?: File;
  metadata: RuntimeAssetUploadMetadata;
}

export interface RuntimeAssetUpdateInput {
  title?: string;
  description?: string;
  tags?: string[];
  licence?: string;
  licenceUrl?: string;
  sourceUrl?: string;
  author?: string;
  attributionRequired?: boolean;
}

export type RuntimeAssetEnabledAction = "enable" | "disable";
