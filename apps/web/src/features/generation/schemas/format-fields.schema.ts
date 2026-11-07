import { zFormatFields } from "@motionile/api-contract";
import { z } from "zod";

import type { FieldsKind, FormatFieldsValue } from "@/features/generation/types/generation.types";

export const MAX_KEY_FEATURES = 8;
export const MAX_FEATURE_CHARS = 120;
export const MIN_TABLE_COLUMNS = 2;
export const MAX_TABLE_COLUMNS = 6;
export const MAX_TABLE_ROWS = 20;
export const MAX_QUOTES = 6;

const HTTPS_URL = /^https:\/\/[^\s<>"'`]+$/;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const CLOCK_TIME = /^\d{2}:\d{2}$/;

const required = (max: number, missing: string, tooLong: string) =>
  z.string().trim().min(1, missing).max(max, tooLong);

const optional = (max: number, tooLong: string) => z.string().trim().max(max, tooLong);

const lines = (text: string): string[] =>
  text
    .split(/\r\n|\n|\r/)
    .map((line) => line.trim())
    .filter((line) => line !== "");

export const productDraftSchema = z.object({
  productName: required(
    80,
    "Enter the product name.",
    "Keep the product name under 80 characters.",
  ),
  ctaText: required(
    60,
    "Enter the call to action, for example Start your free trial.",
    "Keep the call to action under 60 characters.",
  ),
  offer: optional(160, "Keep the offer under 160 characters."),
  url: z
    .string()
    .trim()
    .max(200, "Keep the address under 200 characters.")
    .refine(
      (value) => value === "" || HTTPS_URL.test(value),
      "Use an address that starts with https://.",
    ),
  keyFeatures: z.string().superRefine((text, context) => {
    const items = lines(text);
    if (items.length > MAX_KEY_FEATURES) {
      context.addIssue({ code: "custom", message: "List at most 8 key features." });
    }
    if (items.some((item) => item.length > MAX_FEATURE_CHARS)) {
      context.addIssue({ code: "custom", message: "Keep each feature under 120 characters." });
    }
  }),
});

export const eventDraftSchema = z.object({
  title: required(120, "Enter the event title.", "Keep the title under 120 characters."),
  date: z.string().regex(ISO_DATE, "Choose the event date."),
  startTime: z
    .string()
    .refine((value) => value === "" || CLOCK_TIME.test(value), "Use a time like 18:30."),
  timezone: required(
    64,
    "Enter the time zone, for example Asia/Kolkata.",
    "Keep the time zone under 64 characters.",
  ),
  place: required(
    160,
    "Enter where the event happens or the joining link.",
    "Keep the place under 160 characters.",
  ),
  ctaText: optional(60, "Keep the call to action under 60 characters."),
});

const cellSchema = z.object({
  value: required(40, "Fill in every cell.", "Keep each cell under 40 characters."),
});

export const dataTableDraftSchema = z.object({
  columns: z
    .array(
      z.object({
        value: required(40, "Name every column.", "Keep column names under 40 characters."),
      }),
    )
    .min(MIN_TABLE_COLUMNS, "Add at least 2 columns.")
    .max(MAX_TABLE_COLUMNS, "Use at most 6 columns."),
  rows: z
    .array(z.object({ cells: z.array(cellSchema) }))
    .min(1, "Add at least one row.")
    .max(MAX_TABLE_ROWS, "Use at most 20 rows."),
  sourceNote: required(
    200,
    "Say where the figures come from.",
    "Keep the source note under 200 characters.",
  ),
});

export const quotesDraftSchema = z.object({
  items: z
    .array(
      z.object({
        text: required(280, "Enter the quotation.", "Keep each quotation under 280 characters."),
        speaker: required(80, "Enter who said it.", "Keep the name under 80 characters."),
        role: optional(80, "Keep the role under 80 characters."),
      }),
    )
    .min(1, "Add at least one quotation.")
    .max(MAX_QUOTES, "Use at most 6 quotations."),
});

export const formatFieldsDraftSchema = z.object({
  product: z.object({
    productName: z.string(),
    ctaText: z.string(),
    offer: z.string(),
    url: z.string(),
    keyFeatures: z.string(),
  }),
  event: z.object({
    title: z.string(),
    date: z.string(),
    startTime: z.string(),
    timezone: z.string(),
    place: z.string(),
    ctaText: z.string(),
  }),
  dataTable: z.object({
    columns: z.array(z.object({ value: z.string() })),
    rows: z.array(z.object({ cells: z.array(z.object({ value: z.string() })) })),
    sourceNote: z.string(),
  }),
  quotes: z.object({
    items: z.array(z.object({ text: z.string(), speaker: z.string(), role: z.string() })),
  }),
});

export type FormatFieldsDraft = z.output<typeof formatFieldsDraftSchema>;
export type FormatDraftKey = keyof FormatFieldsDraft;

export const draftKeyOf = {
  product: "product",
  event: "event",
  data_table: "dataTable",
  quotes: "quotes",
} as const satisfies Record<Exclude<FieldsKind, "none">, FormatDraftKey>;

const localTimeZone = (): string => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return "UTC";
  }
};

export const emptyFormatFieldsDraft = (): FormatFieldsDraft => ({
  product: { productName: "", ctaText: "", offer: "", url: "", keyFeatures: "" },
  event: { title: "", date: "", startTime: "", timezone: localTimeZone(), place: "", ctaText: "" },
  dataTable: {
    columns: [{ value: "" }, { value: "" }],
    rows: [{ cells: [{ value: "" }, { value: "" }] }],
    sourceNote: "",
  },
  quotes: { items: [{ text: "", speaker: "", role: "" }] },
});

export const todayIsoDate = (now: Date = new Date()): string => {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${String(now.getFullYear())}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
};

export interface DraftIssue {
  path: (string | number)[];
  message: string;
}

const tableShapeIssues = (draft: FormatFieldsDraft["dataTable"]): DraftIssue[] =>
  draft.rows.flatMap((row, index) =>
    row.cells.length === draft.columns.length
      ? []
      : [{ path: ["rows", index, "cells"], message: "Give every row one value per column." }],
  );

export const formatDraftIssues = (
  kind: FieldsKind,
  draft: FormatFieldsDraft,
  today: string = todayIsoDate(),
): DraftIssue[] => {
  if (kind === "none") {
    return [];
  }
  const key = draftKeyOf[kind];
  const schemas = {
    product: productDraftSchema,
    event: eventDraftSchema,
    dataTable: dataTableDraftSchema,
    quotes: quotesDraftSchema,
  } as const;
  const result = schemas[key].safeParse(draft[key]);
  const issues: DraftIssue[] = result.success
    ? []
    : result.error.issues.map((issue) => ({
        path: issue.path.filter(
          (segment): segment is string | number => typeof segment !== "symbol",
        ),
        message: issue.message,
      }));
  if (kind === "data_table") {
    issues.push(...tableShapeIssues(draft.dataTable));
  }
  if (kind === "event" && ISO_DATE.test(draft.event.date) && draft.event.date < today) {
    issues.push({ path: ["date"], message: "Choose a date that has not passed yet." });
  }
  return issues;
};

const orNull = (value: string): string | null => {
  const trimmed = value.trim();
  return trimmed === "" ? null : trimmed;
};

const formatFieldsCandidate = (kind: Exclude<FieldsKind, "none">, draft: FormatFieldsDraft) => {
  if (kind === "product") {
    const product = draft.product;
    return {
      kind,
      productName: product.productName.trim(),
      ctaText: product.ctaText.trim(),
      offer: orNull(product.offer),
      url: orNull(product.url),
      keyFeatures: lines(product.keyFeatures),
    };
  }
  if (kind === "event") {
    const event = draft.event;
    return {
      kind,
      title: event.title.trim(),
      date: event.date,
      startTime: event.startTime === "" ? null : `${event.startTime}:00`,
      timezone: event.timezone.trim(),
      place: event.place.trim(),
      ctaText: orNull(event.ctaText),
    };
  }
  if (kind === "data_table") {
    const table = draft.dataTable;
    return {
      kind,
      columns: table.columns.map((column) => column.value.trim()),
      rows: table.rows.map((row) => row.cells.map((cell) => cell.value.trim())),
      sourceNote: table.sourceNote.trim(),
    };
  }
  return {
    kind,
    quotes: draft.quotes.items.map((quote) => ({
      text: quote.text.trim(),
      speaker: quote.speaker.trim(),
      role: orNull(quote.role),
    })),
  };
};

export const buildFormatFields = (
  kind: FieldsKind,
  draft: FormatFieldsDraft,
): FormatFieldsValue | null => {
  if (kind === "none") {
    return null;
  }
  const parsed = zFormatFields.safeParse(formatFieldsCandidate(kind, draft));
  return parsed.success ? parsed.data : null;
};

export const readyFormatFields = (
  kind: FieldsKind,
  draft: FormatFieldsDraft,
): FormatFieldsValue | null =>
  formatDraftIssues(kind, draft).length > 0 ? null : buildFormatFields(kind, draft);

export const FORMAT_FIELD_ERROR_PREFIX = "options.formatFields";

export const formatFieldServerMessages = (
  fieldErrors: readonly { field: string; message: string }[],
): string[] =>
  fieldErrors
    .filter(
      (error) =>
        error.field === FORMAT_FIELD_ERROR_PREFIX ||
        error.field.startsWith(`${FORMAT_FIELD_ERROR_PREFIX}.`) ||
        error.field.startsWith("formatFields"),
    )
    .map((error) => error.message);
