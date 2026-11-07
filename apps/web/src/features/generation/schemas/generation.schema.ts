import {
  zAspectName,
  zFeedbackTag,
  zFieldsKind,
  zFormatFields,
  zJobsCreateJobBody,
  zJobsEstimateJobBody,
  zJobsSubmitFeedbackBody,
  zMediaOption,
  zSkillLayer,
  zWebSearchMode,
} from "@motionile/api-contract";
import { z } from "zod";

import {
  buildFormatFields,
  draftKeyOf,
  formatDraftIssues,
  formatFieldsDraftSchema,
} from "@/features/generation/schemas/format-fields.schema";
import type {
  Aspect,
  EstimateInput,
  FeedbackTag,
  JobStatus,
  MediaOption,
  PinnedSkillLayer,
  WebSearchMode,
} from "@/features/generation/types/generation.types";

export const DURATION_MIN_SECONDS = 10;
export const DURATION_MAX_SECONDS = 120;
export const DURATION_STEP_SECONDS = 5;
export const DEFAULT_DURATION_SECONDS = 60;
export const QUERY_MIN_CHARS = 3;
export const QUERY_MAX_CHARS = 2000;
export const INSTRUCTIONS_MAX_CHARS = 2000;
export const ESTIMATE_DEBOUNCE_MS = 400;
export const TOPIC_SEARCH_DEBOUNCE_MS = 300;
export const DEFAULT_STYLE_SLUG = "minimal-dark";
export const MAX_SOURCES_PER_VIDEO = 10;
export const MAX_PINNED_SKILLS = 6;
export const FEEDBACK_COMMENT_MAX_CHARS = 1000;
export const FEEDBACK_TAGS_MAX = 8;
export const FEEDBACK_RATING_MAX = 5;
export const DEFAULT_WEB_SEARCH_MODE: WebSearchMode = "auto";
export const DEFAULT_VIDEO_TYPE = "educational-explainer";
export const DEFAULT_MEDIA_OPTION: MediaOption = "auto";
export const BRAND_DEFAULT = "default";
export const BRAND_NONE = "none";
export const SLUG_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;
export const ALL_ASPECTS = ["16:9", "9:16", "1:1"] as const satisfies readonly Aspect[];

export const aspectChoices = [
  { value: "16:9", label: "16:9", description: "Landscape" },
  { value: "9:16", label: "9:16", description: "Portrait" },
  { value: "1:1", label: "1:1", description: "Square" },
] as const satisfies readonly { value: Aspect; label: string; description: string }[];

export const pinnedLayerLimits = {
  style: 1,
  format: 1,
  visual: 3,
  domain: 2,
} as const satisfies Record<PinnedSkillLayer, number>;

export const pinnedLayerLabels = {
  style: "Style",
  format: "Video type",
  visual: "Visual",
  domain: "Domain",
} as const satisfies Record<PinnedSkillLayer, string>;

export const mediaChoices = [
  {
    value: "auto",
    label: "Stock and generated images",
    description:
      "Licensed stock photos and clips where they fit, and generated illustrations where they help.",
  },
  {
    value: "stock_only",
    label: "Stock media only",
    description: "Only licensed stock photos and clips. Stock media is free.",
  },
  {
    value: "none",
    label: "No images",
    description: "Every scene is drawn with shapes, text and charts only.",
  },
] as const satisfies readonly { value: MediaOption; label: string; description: string }[];

export const webSearchChoices = [
  {
    value: "auto",
    label: "Automatic",
    description: "Search the web only when the topic needs fresh facts.",
  },
  { value: "on", label: "Always", description: "Search the web for every video." },
  { value: "off", label: "Never", description: "Use only what you provide." },
] as const satisfies readonly { value: WebSearchMode; label: string; description: string }[];

export const feedbackTagLabels = {
  accurate: "Accurate",
  clear: "Clear",
  engaging: "Engaging",
  well_paced: "Well paced",
  good_visuals: "Good visuals",
  good_voice: "Good voice",
  inaccurate: "Inaccurate",
  confusing: "Confusing",
  too_fast: "Too fast",
  too_slow: "Too slow",
  weak_visuals: "Weak visuals",
  bad_voice: "Bad voice",
  off_topic: "Off topic",
  sync_issues: "Sync issues",
} as const satisfies Record<FeedbackTag, string>;

export const feedbackTags = zFeedbackTag.options;

export const terminalStatuses = [
  "completed",
  "failed",
  "cancelled",
] as const satisfies readonly JobStatus[];

export const isTerminalStatus = (status: JobStatus | null | undefined): boolean =>
  status !== null &&
  status !== undefined &&
  (terminalStatuses as readonly string[]).includes(status);

export const createJobFormSchema = z
  .object({
    topicId: z.uuid().nullable(),
    topicTitle: z.string().nullable(),
    query: z.string().trim().max(QUERY_MAX_CHARS, "Keep the question under 2,000 characters."),
    durationSeconds: z
      .number()
      .int()
      .min(DURATION_MIN_SECONDS, "Choose at least 10 seconds.")
      .max(DURATION_MAX_SECONDS, "Choose at most 120 seconds."),
    aspects: z.array(zAspectName).min(1, "Choose at least one aspect ratio.").max(3),
    style: z.string().min(1, "Choose a style."),
    voiceId: z.uuid().nullable(),
    language: z.string().min(2, "Choose a language."),
    reviewStoryboard: z.boolean(),
    subtitles: z.boolean(),
    burnInSubtitles: z.boolean(),
    sourceIds: z
      .array(z.uuid())
      .max(MAX_SOURCES_PER_VIDEO, "Choose at most 10 sources for one video."),
    webSearch: zWebSearchMode,
    pinnedSkills: z
      .array(z.object({ id: z.uuid(), slug: z.string().min(1), layer: zSkillLayer }))
      .max(MAX_PINNED_SKILLS, "Pin at most 6 skills."),
    showSourcesCard: z.boolean(),
    videoType: z.string().regex(SLUG_PATTERN, "Choose a video type."),
    fieldsKind: zFieldsKind,
    formatFields: formatFieldsDraftSchema,
    brand: z.string().min(1),
    media: zMediaOption,
  })
  .superRefine((values, context) => {
    if (values.fieldsKind !== "none") {
      const key = draftKeyOf[values.fieldsKind];
      for (const issue of formatDraftIssues(values.fieldsKind, values.formatFields)) {
        context.addIssue({
          code: "custom",
          path: ["formatFields", key, ...issue.path],
          message: issue.message,
        });
      }
    }
    if (values.topicId === null && values.query.length < QUERY_MIN_CHARS) {
      context.addIssue({
        code: "custom",
        path: ["query"],
        message: "Describe what the video should explain, or pick a topic.",
      });
    }
    if (values.burnInSubtitles && !values.subtitles) {
      context.addIssue({
        code: "custom",
        path: ["burnInSubtitles"],
        message: "Turn on subtitles to burn them into the video.",
      });
    }
  });

export type CreateJobFormValues = z.output<typeof createJobFormSchema>;

export const pinnedStyleOf = (values: Pick<CreateJobFormValues, "pinnedSkills">): string | null =>
  values.pinnedSkills.find((skill) => skill.layer === "style")?.slug ?? null;

export const canShowSourcesCard = (
  values: Pick<CreateJobFormValues, "sourceIds" | "webSearch">,
): boolean => values.sourceIds.length > 0 || values.webSearch !== "off";

export const brandRequestOptions = (
  brand: string,
): { useBrand: boolean; brandProfileId: string | null } => {
  if (brand === BRAND_NONE) {
    return { useBrand: false, brandProfileId: null };
  }
  return { useBrand: true, brandProfileId: brand === BRAND_DEFAULT ? null : z.uuid().parse(brand) };
};

export const buildCreateRequest = (values: CreateJobFormValues) =>
  zJobsCreateJobBody.parse({
    topicId: values.topicId,
    query: values.topicId === null ? values.query : null,
    options: {
      durationSeconds: values.durationSeconds,
      aspects: values.aspects,
      style: pinnedStyleOf(values) ?? values.style,
      voiceId: values.voiceId,
      language: values.language,
      reviewStoryboard: values.reviewStoryboard,
      subtitles: values.subtitles,
      burnInSubtitles: values.subtitles && values.burnInSubtitles,
      sourceIds: values.sourceIds,
      webSearch: values.webSearch,
      pinnedSkillIds: values.pinnedSkills.map((skill) => skill.id),
      showSourcesCard: values.showSourcesCard && canShowSourcesCard(values),
      videoType: values.videoType,
      formatFields: buildFormatFields(values.fieldsKind, values.formatFields),
      media: values.media,
      ...brandRequestOptions(values.brand),
    },
  });

const estimateInputSchema = z.object({
  durationSeconds: z.number().int(),
  aspects: z.array(zAspectName),
  voiceId: z.string().nullable(),
  webSearch: zWebSearchMode.nullable(),
  videoType: z.string().nullable(),
  media: zMediaOption.nullable(),
  brand: z.string(),
  formatFields: zFormatFields.nullable(),
});

type CompleteEstimateInput = z.output<typeof estimateInputSchema>;

const completeEstimateInput = (input: EstimateInput): CompleteEstimateInput => ({
  durationSeconds: input.durationSeconds,
  aspects: input.aspects.toSorted(),
  voiceId: input.voiceId,
  webSearch: input.webSearch,
  videoType: input.videoType ?? null,
  media: input.media ?? null,
  brand: input.brand ?? BRAND_DEFAULT,
  formatFields: input.formatFields ?? null,
});

export const estimateSignature = (input: EstimateInput): string =>
  JSON.stringify(completeEstimateInput(input));

export const decodeEstimateSignature = (signature: string): EstimateInput =>
  estimateInputSchema.parse(JSON.parse(signature));

export const buildEstimateRequest = (input: EstimateInput) => {
  const complete = completeEstimateInput(input);
  return zJobsEstimateJobBody.parse({
    options: {
      durationSeconds: complete.durationSeconds,
      aspects: input.aspects,
      voiceId: complete.voiceId,
      webSearch: complete.webSearch,
      ...(complete.videoType === null ? {} : { videoType: complete.videoType }),
      ...(complete.media === null ? {} : { media: complete.media }),
      ...(complete.formatFields === null ? {} : { formatFields: complete.formatFields }),
      ...brandRequestOptions(complete.brand),
    },
  });
};

export const feedbackFormSchema = z.object({
  rating: z
    .number()
    .int()
    .min(1, "Choose a rating from 1 to 5.")
    .max(FEEDBACK_RATING_MAX, "Choose a rating from 1 to 5."),
  tags: z.array(zFeedbackTag).max(FEEDBACK_TAGS_MAX, "Choose at most 8 tags."),
  comment: z.string().max(FEEDBACK_COMMENT_MAX_CHARS, "Keep the comment under 1,000 characters."),
});

export type FeedbackFormValues = z.output<typeof feedbackFormSchema>;

export const buildFeedbackRequest = (values: FeedbackFormValues) => {
  const comment = values.comment.trim();
  return zJobsSubmitFeedbackBody.parse({
    rating: values.rating,
    tags: values.tags,
    comment: comment === "" ? null : comment,
  });
};

export const reviseFormSchema = z.object({
  instructions: z
    .string()
    .trim()
    .min(1, "Tell Motionile what to change.")
    .max(INSTRUCTIONS_MAX_CHARS, "Keep the instructions under 2,000 characters."),
  sceneIds: z.array(z.string()),
  overrideDuration: z.boolean(),
  durationSeconds: z.number().int().min(DURATION_MIN_SECONDS).max(DURATION_MAX_SECONDS),
  overrideStyle: z.boolean(),
  style: z.string(),
});

export type ReviseFormValues = z.output<typeof reviseFormSchema>;

export const regenerateFormSchema = z.object({
  instructions: z
    .string()
    .trim()
    .min(1, "Tell Motionile what to change.")
    .max(INSTRUCTIONS_MAX_CHARS, "Keep the instructions under 2,000 characters."),
});

export type RegenerateFormValues = z.output<typeof regenerateFormSchema>;

export const jobEventSchema = z.object({
  id: z.uuid().nullable(),
  type: z.string(),
  stage: z.string().nullable(),
  payload: z.record(z.string(), z.unknown()),
  at: z.iso.datetime({ offset: true }),
});

export type JobEvent = z.output<typeof jobEventSchema>;

export const TERMINAL_EVENT_TYPES = ["job.completed", "job.failed", "job.cancelled"] as const;

export const isTerminalEvent = (event: JobEvent): boolean =>
  (TERMINAL_EVENT_TYPES as readonly string[]).includes(event.type);

export const parseJobEvent = (raw: string): JobEvent | null => {
  try {
    const parsed = jobEventSchema.safeParse(JSON.parse(raw));
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  }
};
