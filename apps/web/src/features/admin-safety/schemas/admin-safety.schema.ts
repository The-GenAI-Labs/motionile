import {
  zCheckType,
  zInjectionModelId,
  zMotionileEngineSafetyTypesSubjectType,
  zReviewStatus,
  zSubjectTypeInput,
} from "@motionile/api-contract";
import { z } from "zod";

import type {
  CheckType,
  Decision,
  FailClosed,
  InjectionModel,
  ReviewFilters,
  ReviewStatus,
  SafetySettings,
  SafetySettingsUpdate,
  SubjectType,
} from "@/features/admin-safety/types/admin-safety.types";

export const SAFETY_PAGE_SIZE = 25;
export const NOTES_MAX = 2000;
export const MILLI_MAX = 1000;
export const INJECTION_THRESHOLD_MIN = 500;
export const REVIEW_HOLD_HOURS_MIN = 1;
export const REVIEW_HOLD_HOURS_MAX = 720;
export const STATISTICS_RANGES = [1, 7, 30, 90] as const;
export const DEFAULT_STATISTICS_DAYS = 7;
export const DEFAULT_SUBJECT = "";
export const FIRST_OVERRIDE_SUBJECT = "query";

export const CHECK_TYPES = zCheckType.options;
export const REVIEW_STATUSES = zReviewStatus.options;
export const SUBJECT_TYPES = zSubjectTypeInput.options;
export const INJECTION_MODELS = zInjectionModelId.options;

export const checkLabels = {
  moderation: "Moderation",
  injection: "Prompt injection",
  child_safety: "Child safety",
  malware: "Malware",
  likeness: "Likeness",
} as const satisfies Record<CheckType, string>;

export const decisionLabels = {
  allow: "Allowed",
  review: "Review",
  block: "Blocked",
} as const satisfies Record<Decision, string>;

export const reviewStatusLabels = {
  open: "Open",
  approved: "Approved",
  rejected: "Rejected",
} as const satisfies Record<ReviewStatus, string>;

export const subjectTypeLabels = {
  query: "Video request",
  revision_instruction: "Revision instruction",
  storyboard_edit: "Storyboard edit",
  storyboard: "Generated storyboard",
  narration: "Generated narration",
  on_screen_text: "On-screen text",
  caption: "Generated caption",
  article: "Generated article",
  memory: "Memory",
  skill: "Skill",
  knowledge_chunk: "Knowledge passage",
  web_result: "Web result",
  mcp_input: "MCP input",
  contact_message: "Contact message",
  content_report: "Content report",
  publish_caption: "Publish caption",
  generation_prompt: "Image prompt",
  stock_query: "Stock search",
  brand_text: "Brand text",
  pronunciation: "Pronunciation",
  image_generated: "Generated image",
  image_stock: "Stock image",
  clip_frame: "Clip frame",
  avatar: "Avatar",
  logo: "Logo",
  skill_file: "Skill file",
  scene_image: "Scene upload",
  knowledge_document: "Knowledge document",
  voice_sample: "Voice sample",
  consent_recording: "Consent recording",
  music_track: "Music track",
  render_upload: "Render upload",
} as const satisfies Record<SubjectType, string>;

export const injectionModelLabels = {
  "pg2-86m-int8": "Prompt Guard 2 86M (int8)",
  "pg2-22m-int8": "Prompt Guard 2 22M (int8)",
} as const satisfies Record<InjectionModel, string>;

export const failClosedLabels = {
  moderation: "Moderation",
  injection: "Prompt injection",
  childSafety: "Child safety",
  malware: "Malware",
  likeness: "Likeness",
} as const satisfies Record<keyof FailClosed, string>;

export const failClosedKeys = [
  "moderation",
  "injection",
  "childSafety",
  "malware",
  "likeness",
] as const satisfies readonly (keyof FailClosed)[];

export const failClosedCheck = {
  moderation: "moderation",
  injection: "injection",
  childSafety: "child_safety",
  malware: "malware",
  likeness: "likeness",
} as const satisfies Record<keyof FailClosed, CheckType>;

const parseFrom = <T extends string>(options: readonly T[], value: string): T | undefined =>
  (options as readonly string[]).includes(value) ? (value as T) : undefined;

export const reviewFiltersFrom = (
  status: string,
  check: string,
  subject: string,
): ReviewFilters => {
  const parsedStatus = parseFrom(REVIEW_STATUSES, status);
  const parsedCheck = parseFrom(CHECK_TYPES, check);
  const parsedSubject = parseFrom(SUBJECT_TYPES, subject);
  return {
    ...(parsedStatus === undefined ? {} : { status: parsedStatus }),
    ...(parsedCheck === undefined ? {} : { check: parsedCheck }),
    ...(parsedSubject === undefined ? {} : { subjectType: parsedSubject }),
  };
};

export const isSubjectType = (value: string): value is SubjectType =>
  (zMotionileEngineSafetyTypesSubjectType.options as readonly string[]).includes(value);

export const subjectLabel = (subject: string): string =>
  isSubjectType(subject) ? subjectTypeLabels[subject] : subject;

export const formatScore = (score: number): string => score.toFixed(3);

export const resolutionFormSchema = z.object({
  notes: z
    .string()
    .trim()
    .max(NOTES_MAX, `Use at most ${String(NOTES_MAX)} characters.`),
});

export type ResolutionFormValues = z.infer<typeof resolutionFormSchema>;

const CATEGORY_PATTERN = /^[a-z][a-z0-9/_-]{0,63}$/;

const integerText = (min: number, max: number, message: string) =>
  z
    .string()
    .trim()
    .regex(/^\d{1,4}$/, message)
    .refine((value) => Number(value) >= min && Number(value) <= max, message);

const milliText = integerText(0, MILLI_MAX, `Enter a whole number from 0 to ${String(MILLI_MAX)}.`);

const thresholdRowSchema = z.object({
  subject: z.string(),
  category: z.string().trim().regex(CATEGORY_PATTERN, "Use a category name such as violence."),
  review: milliText,
  block: milliText,
});

export const settingsFormSchema = z
  .object({
    thresholds: z.array(thresholdRowSchema),
    failClosed: z.object({
      moderation: z.boolean(),
      injection: z.boolean(),
      childSafety: z.boolean(),
      malware: z.boolean(),
      likeness: z.boolean(),
    }),
    injectionModel: zInjectionModelId,
    injectionThresholdMilli: integerText(
      INJECTION_THRESHOLD_MIN,
      MILLI_MAX,
      `Enter a whole number from ${String(INJECTION_THRESHOLD_MIN)} to ${String(MILLI_MAX)}.`,
    ),
    reviewHoldHours: integerText(
      REVIEW_HOLD_HOURS_MIN,
      REVIEW_HOLD_HOURS_MAX,
      `Enter a whole number of hours from ${String(REVIEW_HOLD_HOURS_MIN)} to ${String(REVIEW_HOLD_HOURS_MAX)}.`,
    ),
  })
  .superRefine((values, context) => {
    const seen = new Set<string>();
    values.thresholds.forEach((row, index) => {
      if (row.subject !== DEFAULT_SUBJECT && !isSubjectType(row.subject)) {
        context.addIssue({
          code: "custom",
          path: ["thresholds", index, "subject"],
          message: "Choose what the override applies to.",
        });
      }
      const key = `${row.subject}|${row.category.trim()}`;
      if (seen.has(key)) {
        context.addIssue({
          code: "custom",
          path: ["thresholds", index, "category"],
          message: "This category already has a threshold here.",
        });
      }
      seen.add(key);
      if (
        /^\d+$/.test(row.review.trim()) &&
        /^\d+$/.test(row.block.trim()) &&
        Number(row.review) > Number(row.block)
      ) {
        context.addIssue({
          code: "custom",
          path: ["thresholds", index, "review"],
          message: "The review threshold cannot be above the block threshold.",
        });
      }
    });
  });

export type SettingsFormValues = z.infer<typeof settingsFormSchema>;
export type ThresholdRow = SettingsFormValues["thresholds"][number];

interface ThresholdPair {
  review: number;
  block: number;
}

type ThresholdPairs = Record<string, ThresholdPair>;

interface ThresholdValue {
  defaults: ThresholdPairs;
  subjects: Record<string, ThresholdPairs>;
}

const sortedRows = (rows: ThresholdRow[]): ThresholdRow[] =>
  rows.toSorted(
    (a, b) => a.subject.localeCompare(b.subject) || a.category.localeCompare(b.category),
  );

export const thresholdRowsOf = (settings: SafetySettings): ThresholdRow[] => {
  const rows: ThresholdRow[] = Object.entries(settings.thresholds.defaults).map(
    ([category, pair]) => ({
      subject: DEFAULT_SUBJECT,
      category,
      review: String(pair.review),
      block: String(pair.block),
    }),
  );
  for (const [subject, pairs] of Object.entries(settings.thresholds.subjects ?? {})) {
    for (const [category, pair] of Object.entries(pairs)) {
      rows.push({ subject, category, review: String(pair.review), block: String(pair.block) });
    }
  }
  return sortedRows(rows);
};

export const settingsFormValues = (settings: SafetySettings): SettingsFormValues => ({
  thresholds: thresholdRowsOf(settings),
  failClosed: { ...settings.failClosed },
  injectionModel: settings.injectionModel,
  injectionThresholdMilli: String(settings.injectionThresholdMilli),
  reviewHoldHours: String(settings.reviewHoldHours),
});

export const thresholdValueOf = (rows: ThresholdRow[]): ThresholdValue => {
  const defaults = new Map<string, ThresholdPair>();
  const subjects = new Map<string, Map<string, ThresholdPair>>();
  for (const row of sortedRows(rows)) {
    const pair = { review: Number(row.review), block: Number(row.block) };
    const category = row.category.trim();
    if (row.subject === DEFAULT_SUBJECT) {
      defaults.set(category, pair);
    } else {
      const pairs = subjects.get(row.subject) ?? new Map<string, ThresholdPair>();
      subjects.set(row.subject, pairs.set(category, pair));
    }
  }
  return {
    defaults: Object.fromEntries(defaults),
    subjects: Object.fromEntries(
      Array.from(subjects, ([subject, pairs]) => [subject, Object.fromEntries(pairs)]),
    ),
  };
};

const sameJson = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

const sameFailClosed = (a: FailClosed, b: FailClosed): boolean =>
  failClosedKeys.every((key) => a[key] === b[key]);

export const toSettingsUpdate = (
  values: SettingsFormValues,
  settings: SafetySettings,
): SafetySettingsUpdate | null => {
  const update: SafetySettingsUpdate = {};
  const thresholds = thresholdValueOf(values.thresholds);
  if (!sameJson(thresholds, thresholdValueOf(thresholdRowsOf(settings)))) {
    update.thresholds = {
      value: { version: 1, ...thresholds },
      version: settings.versions.thresholds,
    };
  }
  if (!sameFailClosed(values.failClosed, settings.failClosed)) {
    update.failClosed = { value: values.failClosed, version: settings.versions.failClosed };
  }
  if (values.injectionModel !== settings.injectionModel) {
    update.injectionModel = {
      value: values.injectionModel,
      version: settings.versions.injectionModel,
    };
  }
  const injection = Number(values.injectionThresholdMilli);
  if (injection !== settings.injectionThresholdMilli) {
    update.injectionThresholdMilli = {
      value: injection,
      version: settings.versions.injectionThresholdMilli,
    };
  }
  const hold = Number(values.reviewHoldHours);
  if (hold !== settings.reviewHoldHours) {
    update.reviewHoldHours = { value: hold, version: settings.versions.reviewHoldHours };
  }
  return Object.keys(update).length === 0 ? null : update;
};
