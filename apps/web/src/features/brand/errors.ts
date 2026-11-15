import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const brandErrorMessages: Readonly<Record<string, string>> = {
  brand_profile_not_found: "That brand profile no longer exists.",
  brand_profile_limit:
    "You have the most brand profiles allowed. Delete one before you create another.",
  brand_profile_name_taken: "You already have a brand profile with this name. Choose another name.",
  brand_logo_required: "Add a logo before you turn on the logo intro or the watermark.",
  brand_list_too_long: "One of the lists is too long. Remove some entries and save again.",
  pronunciation_duplicate: "A term appears twice in the pronunciations. Keep one of them.",
  palette_contrast_low:
    "Some colours do not contrast enough to be readable. Fix the colours marked below and save again.",
  font_unavailable: "That font is no longer available. Choose another font.",
  logo_invalid:
    "The logo could not be read. Use a PNG of 16 to 4,096 pixels per side or a simple SVG, without animation.",
  svg_unsafe:
    "This SVG uses features Motionile does not accept, such as scripts, embedded images, text or links. Convert text to outlines or upload a PNG.",
  image_uploads_unavailable: "Logo uploads are not available right now.",
  upload_malware_detected: "This file did not pass the security scan, so it was not uploaded.",
  upload_too_large_to_scan: "This file is too large to scan. Upload a smaller logo.",
  content_blocked:
    "Something in this profile breaks the content rules, so it was not saved. Change the text and try again.",
  content_held:
    "Something in this profile needs a closer look, so it was not saved. Change the text or try again later.",
  safety_unavailable:
    "The safety check is unavailable right now, so nothing was saved. Try again in a few minutes.",
  voice_not_found: "That voice no longer exists. Choose another voice for the preview.",
  voice_not_available: "That voice is not ready yet. Choose another voice for the preview.",
  brand_preview_unavailable:
    "Turn on the logo intro or the end card and save, then render the preview.",
  brand_preview_not_found: "No preview has been rendered for this profile yet.",
  brand_preview_pending:
    "Another brand preview is still rendering. Wait for it to finish, then render this one.",
};

export const brandPreviewFailureMessages: Readonly<Record<string, string>> = {
  timeout: "The preview took too long to render. Try again.",
  invalid_composition:
    "The preview could not be built from this profile. Check the intro and end card.",
  unsupported_composition: "The logo or a font could not be loaded for the preview. Try again.",
  network_violation: "The preview could not be rendered safely. Try again.",
  validation_failed:
    "The intro or end card did not pass the render checks, for example text that overflows or does not contrast enough. Adjust them and save, then render again.",
  brand_preview_expired: "The preview waited too long for a free render slot. Try again.",
};

export const brandPreviewFailureMessage = (code: string | null): string =>
  (code === null ? undefined : brandPreviewFailureMessages[code]) ??
  "The preview could not be rendered. Try again.";

export const brandErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  return brandErrorMessages[normalized.code] ?? authErrorMessage(error);
};
