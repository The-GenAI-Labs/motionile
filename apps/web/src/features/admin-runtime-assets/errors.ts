import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const adminRuntimeAssetGuidance: Readonly<Record<string, string>> = {
  runtime_asset_not_found: "This asset no longer exists. Reload the list.",
  runtime_asset_slug_taken: "Another asset already uses this slug. Choose a different one.",
  runtime_asset_update_empty: "Change at least one field before saving.",
  runtime_asset_attribution_unsupported:
    "Assets that require attribution cannot be enabled, because rendered videos carry no credits.",
  runtime_asset_too_large:
    "The file or preview is too large. Assets are at most 16 MB and previews 2 MB.",
  lottie_invalid: "The file is not a valid Lottie animation.",
  lottie_expression: "The Lottie file uses expressions. Bake them into keyframes and export again.",
  lottie_randomizer:
    "The Lottie file uses a text randomizer, which cannot render the same way twice.",
  lottie_external_image:
    "The Lottie file links to an image instead of embedding it. Embed PNG, JPEG or WebP images.",
  lottie_text_unsupported:
    "Lottie text layers, fonts and glyphs are not supported. Convert text to shapes.",
  lottie_layer_unsupported:
    "The Lottie file uses a layer type that is not supported. Use shape, solid, image, null and precomposition layers.",
  lottie_too_complex: "The Lottie animation is too long or has too many layers or images.",
  gltf_not_glb: "Only binary glTF (.glb) files are accepted.",
  gltf_invalid: "The GLB file is not valid.",
  gltf_external_uri:
    "The model refers to an external file. Embed every buffer and texture in the GLB.",
  gltf_extension_unsupported:
    "The model uses a glTF extension that is not allowed, such as Draco, meshopt or Basis compression.",
  gltf_too_complex: "The model has too many triangles, meshes, materials or textures.",
  gltf_image_invalid: "A texture in the model is not an embedded PNG or JPEG.",
  image_invalid: "The image could not be read. Upload a PNG, JPEG or WebP file.",
  image_dimensions_too_large: "The image is larger than 4096 pixels on a side.",
  environment_not_equirect: "Environment maps must be exactly twice as wide as tall.",
  preview_invalid: "The preview must be a PNG, JPEG or WebP image.",
  malware_detected: "The file was flagged by the malware scanner and was not stored.",
  content_blocked: "The file was blocked by content screening.",
  safety_unavailable: "Content screening is unavailable. Try again later.",
  image_uploads_unavailable:
    "Image uploads are unavailable until child-safety screening is configured.",
  forbidden: "Your account is not allowed to manage runtime assets.",
  validation_failed: "Check the highlighted fields and try again.",
};

export const adminRuntimeAssetErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.status === 413) {
    return adminRuntimeAssetGuidance["runtime_asset_too_large"] ?? authErrorMessage(error);
  }
  return adminRuntimeAssetGuidance[normalized.code] ?? authErrorMessage(error);
};
