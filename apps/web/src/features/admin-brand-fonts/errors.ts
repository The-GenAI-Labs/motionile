import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const adminBrandFontGuidance: Readonly<Record<string, string>> = {
  brand_font_not_found: "This font is no longer in the library. Reload the page.",
  font_reserved_name:
    "A font with a Reserved Font Name cannot be offered, because Motionile ships it as a subset. Clear the reserved name or keep the font off.",
  font_update_empty: "Nothing changed. Edit a value before saving.",
  forbidden: "Your account is not allowed to manage the font library.",
};

export const adminBrandFontErrorMessage = (error: unknown): string =>
  adminBrandFontGuidance[ApiError.from(error).code] ?? authErrorMessage(error);
