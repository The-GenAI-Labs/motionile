import { zSpecMetadata } from "@motionile/api-contract";
import { z } from "zod";

import type {
  MonitoredTarget,
  PlatformSpec,
  PlatformSpecUpdate,
} from "@/features/admin-publishing/types/admin-publishing.types";

export const ADMIN_PUBLISHING_PAGE_SIZE = 20;
export const DEFAULT_STATISTICS_DAYS = 30;
export const STATISTICS_RANGES = [7, 30, 90] as const;
export const MAX_API_VERSION_CHARS = 40;

const MS_PER_SECOND = 1_000;
const BYTES_PER_MB = 1_048_576;
const SECONDS_PER_MINUTE = 60;
const WHOLE_NUMBER = /^\d+$/;
const DECIMAL_NUMBER = /^\d+(\.\d{1,3})?$/;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export const isUuid = (value: string): boolean => z.uuid().safeParse(value).success;

export const monitorProblems = ["failed", "unknown"] as const;

export const monitorProblemLabels = {
  failed: "Has a failed post",
  unknown: "Has an unknown outcome",
} as const satisfies Record<(typeof monitorProblems)[number], string>;

export const formatSuccessRate = (rate: number | null | undefined): string =>
  rate === null || rate === undefined ? "No data" : `${(rate * 100).toFixed(1)}%`;

export const formatAverageTime = (seconds: number | null | undefined): string => {
  if (seconds === null || seconds === undefined) {
    return "No data";
  }
  if (seconds < SECONDS_PER_MINUTE) {
    return `${seconds.toFixed(0)} s`;
  }
  const minutes = Math.floor(seconds / SECONDS_PER_MINUTE);
  return `${String(minutes)} min ${String(Math.round(seconds % SECONDS_PER_MINUTE))} s`;
};

export const canReprocess = (target: MonitoredTarget, publicationStatus: string): boolean =>
  target.status === "unknown" ||
  ((target.status === "pending" || target.status === "uploading") &&
    publicationStatus === "publishing");

export const specNumberNames = [
  "captionMaxChars",
  "titleMaxChars",
  "hashtagMax",
  "minDurationSeconds",
  "maxDurationSeconds",
  "maxSizeMb",
  "rateLimitPerHour",
  "rateLimitPerDay",
  "accountLimitPerDay",
] as const;

export type SpecNumberName = (typeof specNumberNames)[number];

export interface SpecNumberField {
  label: string;
  hint: string;
  optional: boolean;
  decimal: boolean;
  min: number;
  read: (spec: PlatformSpec) => number | null;
  write: (value: number) => Partial<PlatformSpecUpdate>;
}

export const specNumberFields = {
  captionMaxChars: {
    label: "Caption limit (characters)",
    hint: "Counted with the platform's counting method.",
    optional: false,
    decimal: false,
    min: 1,
    read: (spec) => spec.captionMaxChars,
    write: (value) => ({ captionMaxChars: value }),
  },
  titleMaxChars: {
    label: "Title limit (characters)",
    hint: "Only set for platforms that have titles.",
    optional: true,
    decimal: false,
    min: 1,
    read: (spec) => spec.titleMaxChars ?? null,
    write: (value) => ({ titleMaxChars: value }),
  },
  hashtagMax: {
    label: "Hashtag limit",
    hint: "Only set for platforms with a hashtag limit.",
    optional: true,
    decimal: false,
    min: 0,
    read: (spec) => spec.hashtagMax ?? null,
    write: (value) => ({ hashtagMax: value }),
  },
  minDurationSeconds: {
    label: "Shortest video (seconds)",
    hint: "Videos shorter than this are refused.",
    optional: false,
    decimal: true,
    min: 0,
    read: (spec) => spec.minDurationMs / MS_PER_SECOND,
    write: (value) => ({ minDurationMs: Math.round(value * MS_PER_SECOND) }),
  },
  maxDurationSeconds: {
    label: "Longest video (seconds)",
    hint: "Videos longer than this are refused.",
    optional: false,
    decimal: true,
    min: 1,
    read: (spec) => spec.maxDurationMs / MS_PER_SECOND,
    write: (value) => ({ maxDurationMs: Math.round(value * MS_PER_SECOND) }),
  },
  maxSizeMb: {
    label: "Largest file (MB)",
    hint: "Files larger than this are refused.",
    optional: false,
    decimal: true,
    min: 1,
    read: (spec) => spec.maxSizeBytes / BYTES_PER_MB,
    write: (value) => ({ maxSizeBytes: Math.round(value * BYTES_PER_MB) }),
  },
  rateLimitPerHour: {
    label: "Posts per hour",
    hint: "Applied to every account of this platform.",
    optional: false,
    decimal: false,
    min: 1,
    read: (spec) => spec.rateLimitPerHour,
    write: (value) => ({ rateLimitPerHour: value }),
  },
  rateLimitPerDay: {
    label: "Posts per day",
    hint: "Leave unset when the platform publishes no daily limit.",
    optional: true,
    decimal: false,
    min: 1,
    read: (spec) => spec.rateLimitPerDay ?? null,
    write: (value) => ({ rateLimitPerDay: value }),
  },
  accountLimitPerDay: {
    label: "Posts per account per day",
    hint: "Leave unset when the platform publishes no per-account daily limit.",
    optional: true,
    decimal: false,
    min: 1,
    read: (spec) => spec.accountLimitPerDay ?? null,
    write: (value) => ({ accountLimitPerDay: value }),
  },
} as const satisfies Record<SpecNumberName, SpecNumberField>;

export const clearableNames = [
  "titleMaxChars",
  "hashtagMax",
  "rateLimitPerDay",
  "accountLimitPerDay",
  "apiVersion",
] as const;

export type ClearableName = (typeof clearableNames)[number];

export const clearableLabels = {
  titleMaxChars: specNumberFields.titleMaxChars.label,
  hashtagMax: specNumberFields.hashtagMax.label,
  rateLimitPerDay: specNumberFields.rateLimitPerDay.label,
  accountLimitPerDay: specNumberFields.accountLimitPerDay.label,
  apiVersion: "API version",
} as const satisfies Record<ClearableName, string>;

const clearUpdates = {
  titleMaxChars: { titleMaxChars: null },
  hashtagMax: { hashtagMax: null },
  rateLimitPerDay: { rateLimitPerDay: null },
  accountLimitPerDay: { accountLimitPerDay: null },
  apiVersion: { apiVersion: null },
} as const satisfies Record<ClearableName, Partial<PlatformSpecUpdate>>;

export const isClearable = (name: string): name is ClearableName =>
  (clearableNames as readonly string[]).includes(name);

export type SpecFormValues = Record<SpecNumberName, string> & {
  isEnabled: boolean;
  apiVersion: string;
  verifiedOn: string;
  clear: Record<ClearableName, boolean>;
};

const numberText = (value: number | null): string =>
  value === null ? "" : String(Number(value.toFixed(3)));

const existingMetadata = (spec: PlatformSpec) => {
  const parsed = zSpecMetadata.safeParse(spec.metadata);
  return parsed.success ? parsed.data : null;
};

export const specFormValues = (spec: PlatformSpec): SpecFormValues => ({
  isEnabled: spec.isEnabled,
  apiVersion: spec.apiVersion ?? "",
  verifiedOn: existingMetadata(spec)?.verifiedOn ?? "",
  clear: {
    titleMaxChars: false,
    hashtagMax: false,
    rateLimitPerDay: false,
    accountLimitPerDay: false,
    apiVersion: false,
  },
  captionMaxChars: numberText(specNumberFields.captionMaxChars.read(spec)),
  titleMaxChars: numberText(specNumberFields.titleMaxChars.read(spec)),
  hashtagMax: numberText(specNumberFields.hashtagMax.read(spec)),
  minDurationSeconds: numberText(specNumberFields.minDurationSeconds.read(spec)),
  maxDurationSeconds: numberText(specNumberFields.maxDurationSeconds.read(spec)),
  maxSizeMb: numberText(specNumberFields.maxSizeMb.read(spec)),
  rateLimitPerHour: numberText(specNumberFields.rateLimitPerHour.read(spec)),
  rateLimitPerDay: numberText(specNumberFields.rateLimitPerDay.read(spec)),
  accountLimitPerDay: numberText(specNumberFields.accountLimitPerDay.read(spec)),
});

const numberSchema = (field: SpecNumberField) =>
  z
    .string()
    .trim()
    .superRefine((value, context) => {
      if (value === "") {
        if (!field.optional) {
          context.addIssue({ code: "custom", message: `${field.label} is required.` });
        }
        return;
      }
      const pattern = field.decimal ? DECIMAL_NUMBER : WHOLE_NUMBER;
      if (!pattern.test(value) || Number(value) < field.min) {
        const kind = field.decimal ? "a number" : "a whole number";
        context.addIssue({
          code: "custom",
          message: `${field.label} must be ${kind} of at least ${String(field.min)}.`,
        });
      }
    });

export const specFormSchema = z
  .object({
    isEnabled: z.boolean(),
    apiVersion: z.string().trim().max(MAX_API_VERSION_CHARS, "The API version is too long."),
    verifiedOn: z
      .string()
      .trim()
      .refine((value) => value === "" || ISO_DATE.test(value), "Enter a valid date."),
    clear: z.object({
      titleMaxChars: z.boolean(),
      hashtagMax: z.boolean(),
      rateLimitPerDay: z.boolean(),
      accountLimitPerDay: z.boolean(),
      apiVersion: z.boolean(),
    }),
    captionMaxChars: numberSchema(specNumberFields.captionMaxChars),
    titleMaxChars: numberSchema(specNumberFields.titleMaxChars),
    hashtagMax: numberSchema(specNumberFields.hashtagMax),
    minDurationSeconds: numberSchema(specNumberFields.minDurationSeconds),
    maxDurationSeconds: numberSchema(specNumberFields.maxDurationSeconds),
    maxSizeMb: numberSchema(specNumberFields.maxSizeMb),
    rateLimitPerHour: numberSchema(specNumberFields.rateLimitPerHour),
    rateLimitPerDay: numberSchema(specNumberFields.rateLimitPerDay),
    accountLimitPerDay: numberSchema(specNumberFields.accountLimitPerDay),
  })
  .refine((values) => Number(values.minDurationSeconds) <= Number(values.maxDurationSeconds), {
    message: "The shortest video cannot be longer than the longest.",
    path: ["minDurationSeconds"],
  });

const clearsExistingValue = (
  name: ClearableName,
  values: SpecFormValues,
  initial: SpecFormValues,
): boolean => values.clear[name] && initial[name] !== "";

export const buildSpecUpdate = (
  spec: PlatformSpec,
  values: SpecFormValues,
): PlatformSpecUpdate | null => {
  const initial = specFormValues(spec);
  let update: PlatformSpecUpdate = { version: spec.version };
  let changed = false;
  for (const name of specNumberNames) {
    const value = values[name].trim();
    if (isClearable(name) && clearsExistingValue(name, values, initial)) {
      update = { ...update, ...clearUpdates[name] };
      changed = true;
    } else if (value !== "" && value !== initial[name]) {
      update = { ...update, ...specNumberFields[name].write(Number(value)) };
      changed = true;
    }
  }
  if (values.isEnabled !== initial.isEnabled) {
    update = { ...update, isEnabled: values.isEnabled };
    changed = true;
  }
  const apiVersion = values.apiVersion.trim();
  if (clearsExistingValue("apiVersion", values, initial)) {
    update = { ...update, ...clearUpdates.apiVersion };
    changed = true;
  } else if (apiVersion !== "" && apiVersion !== initial.apiVersion) {
    update = { ...update, apiVersion };
    changed = true;
  }
  const verifiedOn = values.verifiedOn.trim();
  const metadata = existingMetadata(spec);
  if (verifiedOn !== "" && verifiedOn !== initial.verifiedOn && metadata !== null) {
    update = { ...update, metadata: { ...metadata, verifiedOn } };
    changed = true;
  }
  return changed ? update : null;
};

export const sourceUrlsOf = (spec: PlatformSpec): string[] =>
  existingMetadata(spec)?.sourceUrls ?? [];

export const verifiedOnOf = (spec: PlatformSpec): string | null =>
  existingMetadata(spec)?.verifiedOn ?? null;
