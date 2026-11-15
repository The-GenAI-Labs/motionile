import { z } from "zod";

import { generationErrorMessage } from "@/features/generation/errors";
import type {
  Aspect,
  MediaRequest,
  StockKind,
  StockOrientation,
} from "@/features/generation/types/generation.types";
import { ApiError } from "@/lib/api/api-error";

export const SCENE_UPLOAD_DEFAULT_MAX_BYTES = 10 * 1024 * 1024;
const MEBIBYTE = 1024 * 1024;
export const SCENE_UPLOAD_TYPES = ["image/png", "image/jpeg", "image/webp"] as const;
export const STOCK_QUERY_MAX_CHARS = 100;
export const STOCK_PREVIEW_HOSTS = ["cdn.pixabay.com", "images.pexels.com"] as const;

export const mediaRoleLabels = {
  background: "Background",
  illustration: "Illustration",
  photo: "Photo",
  "b-roll": "Video clip",
  icon: "Icon",
} as const satisfies Record<MediaRequest["role"], string>;

export const stockKindOf = (request: Pick<MediaRequest, "role">): StockKind =>
  request.role === "b-roll" ? "video" : "photo";

export const orientationOf = (aspects: readonly Aspect[]): StockOrientation => {
  if (aspects.length !== 1) {
    return "landscape";
  }
  const [only] = aspects;
  if (only === "9:16") {
    return "portrait";
  }
  return only === "1:1" ? "square" : "landscape";
};

export const stockQueryFrom = (description: string): string =>
  description.trim().slice(0, STOCK_QUERY_MAX_CHARS);

export const uploadSizeLabel = (maxBytes: number): string => {
  const megabytes = Math.floor((maxBytes / MEBIBYTE) * 10) / 10;
  return `${String(megabytes)} MB`;
};

export const createSceneUploadFormSchema = (maxBytes: number) =>
  z.object({
    file: z
      .instanceof(File, { message: "Choose an image to upload." })
      .refine(
        (file) => (SCENE_UPLOAD_TYPES as readonly string[]).includes(file.type),
        "Choose a PNG, JPEG or WebP image.",
      )
      .refine(
        (file) => file.size <= maxBytes,
        `Choose an image of ${uploadSizeLabel(maxBytes)} or less.`,
      )
      .nullable()
      .refine((file) => file !== null, "Choose an image to upload."),
    rightsAttested: z.boolean().refine((value) => value, {
      message: "Confirm that you have the rights to use this image.",
    }),
  });

export type SceneUploadFormValues = z.input<ReturnType<typeof createSceneUploadFormSchema>>;

export const sceneMediaErrorMessages: Readonly<Record<string, string>> = {
  rights_attestation_required: "Confirm that you have the rights to use this image.",
  scene_upload_invalid: "This file is not a PNG, JPEG or WebP image that Motionile can read.",
  scene_upload_too_large: "This image is larger than 10 MB. Choose a smaller one.",
  image_uploads_unavailable: "Image uploads are not available right now.",
  upload_malware_detected: "This file did not pass the security scan, so it was not uploaded.",
  media_unavailable: "Scene images are turned off right now.",
  stock_unavailable: "Stock media is not available right now. Try again later.",
  stock_item_not_found: "That stock item is no longer available. Choose another one.",
  policy_likeness:
    "Stock media cannot show real people, brands or logos. Try describing the scene instead.",
};

export const sceneMediaErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  return sceneMediaErrorMessages[normalized.code] ?? generationErrorMessage(normalized);
};
