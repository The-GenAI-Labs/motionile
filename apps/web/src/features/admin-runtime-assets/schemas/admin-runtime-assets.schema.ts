import { zRuntimeAssetKind } from "@motionile/api-contract";
import { z } from "zod";

import type {
  RuntimeAsset,
  RuntimeAssetKind,
  RuntimeAssetUpdateInput,
  RuntimeAssetUploadInput,
} from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";

export const TAG_SEPARATOR = ",";
export const RUNTIME_ASSET_MAX_BYTES = 16 * 1024 * 1024;
export const PREVIEW_MAX_BYTES = 2 * 1024 * 1024;
export const MAX_TITLE_LENGTH = 120;
export const MAX_DESCRIPTION_LENGTH = 500;
export const MAX_LICENCE_LENGTH = 120;
export const MAX_AUTHOR_LENGTH = 120;
export const MAX_URL_LENGTH = 2000;
export const MAX_SLUG_LENGTH = 64;
export const MAX_TAGS = 12;
export const MAX_TAG_LENGTH = 32;
export const SLUG_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;
export const HTTPS_URL_PATTERN = /^https:\/\/\S+$/;
export const CC0_LICENCE = "CC0-1.0";
export const CC0_URL = "https://creativecommons.org/publicdomain/zero/1.0/";
export const SLUG_MESSAGE =
  "Use lowercase letters and digits in words joined by single hyphens, for example icon-check.";

export const RUNTIME_ASSET_KINDS = zRuntimeAssetKind.options;

export const runtimeAssetKindLabels = {
  lottie: "Lottie animation",
  gltf: "3D model (GLB)",
  texture: "Texture",
  environment: "Environment map",
} as const satisfies Record<RuntimeAssetKind, string>;

export const runtimeAssetKindAccept = {
  lottie: ".json,application/json",
  gltf: ".glb,model/gltf-binary",
  texture: ".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp",
  environment: ".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp",
} as const satisfies Record<RuntimeAssetKind, string>;

export const runtimeAssetKindHints = {
  lottie:
    "Lottie JSON without expressions, text randomizers, text layers or external images. Embedded PNG, JPEG or WebP images are scanned.",
  gltf: "Binary glTF (.glb) with embedded buffers and textures only. Draco, meshopt and Basis compression are not supported.",
  texture: "PNG, JPEG or WebP, at most 4096 pixels on each side.",
  environment: "An equirectangular PNG, JPEG or WebP, exactly twice as wide as tall.",
} as const satisfies Record<RuntimeAssetKind, string>;

export const PREVIEW_ACCEPT = ".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp";

export const parseTags = (value: string): string[] => [
  ...new Set(
    value
      .split(TAG_SEPARATOR)
      .map((tag) => tag.trim().toLowerCase())
      .filter((tag) => tag !== ""),
  ),
];

const requiredText = (label: string, max: number) =>
  z
    .string()
    .trim()
    .min(1, `${label} is required.`)
    .max(max, `${label} must be at most ${String(max)} characters.`);

const httpsUrl = z
  .string()
  .trim()
  .max(MAX_URL_LENGTH, "The URL is too long.")
  .regex(HTTPS_URL_PATTERN, "Enter an https URL without spaces.");

const tagsField = z.string().superRefine((value, ctx) => {
  const tags = parseTags(value);
  if (tags.length > MAX_TAGS) {
    ctx.addIssue({ code: "custom", message: `Use at most ${String(MAX_TAGS)} tags.` });
  }
  if (tags.some((tag) => tag.length > MAX_TAG_LENGTH || !SLUG_PATTERN.test(tag))) {
    ctx.addIssue({
      code: "custom",
      message: `Each tag is lowercase words joined by hyphens, at most ${String(MAX_TAG_LENGTH)} characters.`,
    });
  }
});

const fileField = (label: string, maxBytes: number) =>
  z
    .custom<File>((value) => value instanceof File)
    .optional()
    .superRefine((file, ctx) => {
      if (file === undefined) {
        return;
      }
      if (file.size === 0) {
        ctx.addIssue({ code: "custom", message: `The ${label} is empty.` });
      } else if (file.size > maxBytes) {
        ctx.addIssue({
          code: "custom",
          message: `The ${label} is larger than ${String(maxBytes / (1024 * 1024))} MB.`,
        });
      }
    });

export const assetFormSchema = z.object({
  file: fileField("file", RUNTIME_ASSET_MAX_BYTES),
  preview: fileField("preview", PREVIEW_MAX_BYTES),
  kind: zRuntimeAssetKind,
  slug: z
    .string()
    .trim()
    .max(MAX_SLUG_LENGTH, `The slug must be at most ${String(MAX_SLUG_LENGTH)} characters.`)
    .regex(SLUG_PATTERN, SLUG_MESSAGE),
  title: requiredText("Title", MAX_TITLE_LENGTH),
  description: requiredText("Description", MAX_DESCRIPTION_LENGTH),
  tags: tagsField,
  licence: requiredText("Licence", MAX_LICENCE_LENGTH),
  licenceUrl: httpsUrl,
  sourceUrl: httpsUrl,
  author: requiredText("Author", MAX_AUTHOR_LENGTH),
  attributionRequired: z.boolean(),
});

export type AssetFormValues = z.infer<typeof assetFormSchema>;

export const uploadFormSchema = assetFormSchema.superRefine((values, ctx) => {
  if (values.file === undefined) {
    ctx.addIssue({ code: "custom", path: ["file"], message: "Choose a file to upload." });
  }
});

export const emptyAssetFormValues: AssetFormValues = {
  kind: "lottie",
  slug: "",
  title: "",
  description: "",
  tags: "",
  licence: CC0_LICENCE,
  licenceUrl: CC0_URL,
  sourceUrl: "",
  author: "",
  attributionRequired: false,
};

export const assetFormValues = (asset: RuntimeAsset): AssetFormValues => ({
  kind: asset.kind,
  slug: asset.slug,
  title: asset.title,
  description: asset.description,
  tags: asset.tags.join(", "),
  licence: asset.licence,
  licenceUrl: asset.licenceUrl,
  sourceUrl: asset.sourceUrl,
  author: asset.author,
  attributionRequired: asset.attributionRequired,
});

export const toUploadInput = (values: AssetFormValues): RuntimeAssetUploadInput => {
  if (values.file === undefined) {
    throw new Error("A file is required.");
  }
  return {
    file: values.file,
    ...(values.preview === undefined ? {} : { preview: values.preview }),
    metadata: {
      kind: values.kind,
      slug: values.slug,
      title: values.title,
      description: values.description,
      tags: parseTags(values.tags),
      licence: values.licence,
      licenceUrl: values.licenceUrl,
      sourceUrl: values.sourceUrl,
      author: values.author,
      attributionRequired: values.attributionRequired,
    },
  };
};

const sameTags = (left: readonly string[], right: readonly string[]): boolean =>
  left.length === right.length && left.every((tag, index) => tag === right[index]);

export const toUpdateInput = (
  values: AssetFormValues,
  asset: RuntimeAsset,
): RuntimeAssetUpdateInput => {
  const tags = parseTags(values.tags);
  return {
    ...(values.title === asset.title ? {} : { title: values.title }),
    ...(values.description === asset.description ? {} : { description: values.description }),
    ...(sameTags(tags, asset.tags) ? {} : { tags }),
    ...(values.licence === asset.licence ? {} : { licence: values.licence }),
    ...(values.licenceUrl === asset.licenceUrl ? {} : { licenceUrl: values.licenceUrl }),
    ...(values.sourceUrl === asset.sourceUrl ? {} : { sourceUrl: values.sourceUrl }),
    ...(values.author === asset.author ? {} : { author: values.author }),
    ...(values.attributionRequired === asset.attributionRequired
      ? {}
      : { attributionRequired: values.attributionRequired }),
  };
};

export const hasUpdateChanges = (input: RuntimeAssetUpdateInput): boolean =>
  Object.keys(input).length > 0;

export const isSecureUrl = (value: string): boolean => HTTPS_URL_PATTERN.test(value);

export const formatAssetSize = (bytes: number): string => {
  if (bytes < 1024) {
    return `${String(bytes)} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
};
