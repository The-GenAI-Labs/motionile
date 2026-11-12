import type { RuntimeAsset } from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";

export const ASSET_ID = "0199eb00-1b2c-7d3e-8f40-5a6b7c8d9f01";

export const runtimeAsset = (overrides: Partial<RuntimeAsset> = {}): RuntimeAsset => ({
  id: ASSET_ID,
  kind: "lottie",
  slug: "icon-check",
  title: "Check mark",
  description: "A circle that draws itself, then a check mark inside it.",
  tags: ["icon", "success"],
  contentType: "application/json",
  sizeBytes: 1736,
  sha256: "a".repeat(64),
  licence: "CC0-1.0",
  licenceUrl: "https://creativecommons.org/publicdomain/zero/1.0/",
  sourceUrl:
    "https://github.com/The-GenAI-Labs/motionile/tree/develop/apps/server/seeds/runtime_assets/icon-check",
  author: "Motionile",
  attributionRequired: false,
  enabled: true,
  previewUrl: "http://localhost:9000/motionile/runtime-assets/x/preview.webp?X-Amz-Signature=abc",
  downloadUrl: "http://localhost:9000/motionile/runtime-assets/x/asset.json?X-Amz-Signature=abc",
  metadata: { durationMs: 2000 },
  createdBy: null,
  createdAt: "2026-11-08T09:30:00.000Z",
  updatedAt: "2026-11-08T09:30:00.000Z",
  ...overrides,
});

export const disabledModel = runtimeAsset({
  id: "0199eb00-1b2c-7d3e-8f40-5a6b7c8d9f03",
  kind: "gltf",
  slug: "device-phone",
  title: "Phone",
  tags: [],
  contentType: "model/gltf-binary",
  sizeBytes: 2_500_000,
  enabled: false,
  previewUrl: null,
});
