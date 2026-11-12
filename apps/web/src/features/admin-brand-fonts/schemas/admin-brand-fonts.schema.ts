import { zFontCategory } from "@motionile/api-contract";
import { z } from "zod";

import type {
  AdminFont,
  FontCategory,
  FontScript,
  FontUpdate,
} from "@/features/admin-brand-fonts/types/admin-brand-fonts.types";

export const LICENSE_NAME_MAX = 120;
export const LICENSE_URL_MAX = 2000;
export const RESERVED_NAME_MAX = 80;
export const SORT_ORDER_MAX = 32767;

export const FONT_CATEGORIES = zFontCategory.options;

export const fontCategoryLabels = {
  sans: "Sans serif",
  serif: "Serif",
  display: "Display",
  mono: "Monospace",
} as const satisfies Record<FontCategory, string>;

export const fontScriptLabels = {
  latin: "Latin",
  devanagari: "Devanagari",
} as const satisfies Record<FontScript, string>;

export const fontFormSchema = z.object({
  category: zFontCategory,
  licenseName: z
    .string()
    .trim()
    .min(1, "Enter the license name.")
    .max(LICENSE_NAME_MAX, `Use at most ${String(LICENSE_NAME_MAX)} characters.`),
  licenseUrl: z
    .string()
    .trim()
    .max(LICENSE_URL_MAX, `Use at most ${String(LICENSE_URL_MAX)} characters.`)
    .regex(/^https:\/\/\S+$/, "Enter an address that starts with https://."),
  reservedFontName: z
    .string()
    .trim()
    .max(RESERVED_NAME_MAX, `Use at most ${String(RESERVED_NAME_MAX)} characters.`),
  sortOrder: z
    .string()
    .trim()
    .regex(/^\d{1,5}$/, `Enter a whole number from 0 to ${String(SORT_ORDER_MAX)}.`)
    .refine(
      (value) => Number(value) <= SORT_ORDER_MAX,
      `Enter a whole number from 0 to ${String(SORT_ORDER_MAX)}.`,
    ),
});

export type FontFormValues = z.infer<typeof fontFormSchema>;

export const fontFormValues = (font: AdminFont): FontFormValues => ({
  category: font.category,
  licenseName: font.licenseName,
  licenseUrl: font.licenseUrl,
  reservedFontName: font.reservedFontName ?? "",
  sortOrder: String(font.sortOrder),
});

export const toFontUpdate = (values: FontFormValues, font: AdminFont): FontUpdate => {
  const reserved = values.reservedFontName === "" ? null : values.reservedFontName;
  const sortOrder = Number(values.sortOrder);
  return {
    ...(values.category === font.category ? {} : { category: values.category }),
    ...(values.licenseName === font.licenseName ? {} : { licenseName: values.licenseName }),
    ...(values.licenseUrl === font.licenseUrl ? {} : { licenseUrl: values.licenseUrl }),
    ...(reserved === font.reservedFontName ? {} : { reservedFontName: reserved }),
    ...(sortOrder === font.sortOrder ? {} : { sortOrder }),
  };
};

export const hasFontChanges = (update: FontUpdate): boolean => Object.keys(update).length > 0;

export const weightsLabel = (font: Pick<AdminFont, "weights" | "isVariable">): string => {
  const sorted = font.weights.toSorted((a, b) => a - b);
  if (sorted.length === 0) {
    return "None";
  }
  const first = sorted[0] ?? 0;
  const last = sorted.at(-1) ?? first;
  if (font.isVariable && sorted.length > 1) {
    return `${String(first)} to ${String(last)} (variable)`;
  }
  return sorted.join(", ");
};
