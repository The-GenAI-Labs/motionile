import type {
  zAdminBrandFontView,
  zBrandFontUpdateRequest,
  zFontCategory,
  zFontScript,
} from "@motionile/api-contract";
import type { z } from "zod";

export type AdminFont = z.output<typeof zAdminBrandFontView>;
export type FontCategory = z.output<typeof zFontCategory>;
export type FontScript = z.output<typeof zFontScript>;
export type FontUpdate = z.input<typeof zBrandFontUpdateRequest>;
