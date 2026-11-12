import {
  zBrandProfileCreateRequest,
  zBrandProfileUpdateRequest,
  zCaptionBackground,
  zCaptionPosition,
  zEndCard,
  zIntroMotion,
  zIntroSpec,
  zTonePreset,
  zWatermark,
  zWatermarkPosition,
} from "@motionile/api-contract";
import { z } from "zod";

import { isHexColor } from "@/features/brand/contrast";
import type {
  BrandProfile,
  BrandProfileCreateInput,
  BrandProfileUpdateInput,
  TonePreset,
  WatermarkPosition,
} from "@/features/brand/types/brand.types";

export const MAX_HASHTAGS = 30;
export const DEFAULT_MAX_BANNED_WORDS = 200;
export const DEFAULT_MAX_PRONUNCIATIONS = 200;
export const DEFAULT_LOGO_MAX_BYTES = 2 * 1024 * 1024;
export const LOGO_TYPES = ["image/png", "image/svg+xml"] as const;

const LANGUAGE = /^[a-z]{2,3}(-[A-Z]{2})?$/;
const HANDLE = /^[^\s<>"']{1,40}$/;
const HTTPS_URL = /^https:\/\/[^\s<>"']+$/;
const HASHTAG = /^[^\s#,]{1,100}$/;

export const toneLabels = {
  friendly: "Friendly",
  professional: "Professional",
  playful: "Playful",
  bold: "Bold",
  calm: "Calm",
  authoritative: "Authoritative",
  custom: "Custom",
} as const satisfies Record<TonePreset, string>;

export const watermarkPositionLabels = {
  "top-left": "Top left",
  "top-right": "Top right",
  "bottom-left": "Bottom left",
  "bottom-right": "Bottom right",
} as const satisfies Record<WatermarkPosition, string>;

export const splitList = (text: string): string[] =>
  text
    .split(/[\n,]+/)
    .map((item) => item.trim())
    .filter((item) => item !== "");

export const parseHashtags = (text: string): string[] => {
  const seen = new Set<string>();
  return text
    .split(/[\s,]+/)
    .map((item) => item.replace(/^#+/, "").trim())
    .filter((item) => {
      const key = item.toLowerCase();
      if (item === "" || seen.has(key)) {
        return false;
      }
      seen.add(key);
      return true;
    });
};

const hex = (label: string) =>
  z.string().refine(isHexColor, `Write the ${label} as #RRGGBB, for example #1A2B3C.`);

const optionalText = (max: number, message: string) => z.string().trim().max(max, message);

export const pronunciationDraftSchema = z
  .object({
    term: z
      .string()
      .trim()
      .min(1, "Enter the word or name.")
      .max(64, "Keep the term under 64 characters."),
    spokenAs: optionalText(128, "Keep the spoken form under 128 characters."),
    ipa: optionalText(128, "Keep the IPA under 128 characters."),
    caseSensitive: z.boolean(),
    wholeWord: z.boolean(),
  })
  .refine((entry) => entry.spokenAs !== "" || entry.ipa !== "", {
    message: "Say how it is spoken, or give the IPA.",
    path: ["spokenAs"],
  });

export interface BrandLimits {
  maxBannedWords: number;
  maxPronunciations: number;
}

export const brandFormSchema = (limits: BrandLimits) =>
  z
    .object({
      name: z
        .string()
        .trim()
        .min(1, "Give the profile a name.")
        .max(80, "Keep the name under 80 characters."),
      niche: optionalText(120, "Keep the niche under 120 characters."),
      audience: optionalText(200, "Keep the audience under 200 characters."),
      tonePreset: zTonePreset,
      toneNotes: optionalText(500, "Keep the tone notes under 500 characters."),
      language: z.string().regex(LANGUAGE, "Choose a language."),
      palette: z.object({
        background: hex("background colour"),
        surface: hex("surface colour"),
        text: hex("text colour"),
        mutedText: hex("muted text colour"),
        accent: hex("accent colour"),
        secondary: hex("secondary colour"),
      }),
      headingFont: z.string().min(1, "Choose a heading font."),
      bodyFont: z.string().min(1, "Choose a body font."),
      intro: z.object({
        enabled: z.boolean(),
        durationMs: z.number().int().min(1000).max(3000),
        motion: zIntroMotion,
      }),
      watermark: z.object({
        enabled: z.boolean(),
        position: zWatermarkPosition,
        opacityPercent: z.number().int().min(10).max(80),
        scalePercent: z.number().int().min(5).max(20),
      }),
      captionStyle: z.object({
        font: z.string().min(1),
        sizePercent: z.number().int().min(80).max(140),
        textColor: hex("caption text colour"),
        background: zCaptionBackground,
        backgroundColor: hex("caption background colour"),
        backgroundOpacityPercent: z.number().int().min(0).max(100),
        position: zCaptionPosition,
      }),
      endCard: z.object({
        enabled: z.boolean(),
        ctaText: optionalText(60, "Keep the call to action under 60 characters."),
        handle: z
          .string()
          .trim()
          .refine(
            (value) => value === "" || HANDLE.test(value),
            "Use a handle of up to 40 characters without spaces.",
          ),
        url: z
          .string()
          .trim()
          .max(200, "Keep the address under 200 characters.")
          .refine(
            (value) => value === "" || HTTPS_URL.test(value),
            "Use an address that starts with https://.",
          ),
        durationMs: z.number().int().min(2000).max(5000),
        showCredits: z.boolean(),
      }),
      hashtags: z.string().superRefine((text, context) => {
        const tags = parseHashtags(text);
        if (tags.length > MAX_HASHTAGS) {
          context.addIssue({ code: "custom", message: "Use at most 30 hashtags." });
        }
        if (tags.some((tag) => !HASHTAG.test(tag))) {
          context.addIssue({
            code: "custom",
            message: "Hashtags cannot contain spaces or commas and must be under 100 characters.",
          });
        }
      }),
      bannedWords: z.string().superRefine((text, context) => {
        const words = splitList(text);
        if (words.length > limits.maxBannedWords) {
          context.addIssue({
            code: "custom",
            message: `Use at most ${String(limits.maxBannedWords)} banned words.`,
          });
        }
        if (words.some((word) => word.length > 64)) {
          context.addIssue({
            code: "custom",
            message: "Keep each banned word under 64 characters.",
          });
        }
      }),
      pronunciations: z
        .array(pronunciationDraftSchema)
        .max(
          limits.maxPronunciations,
          `Use at most ${String(limits.maxPronunciations)} pronunciations.`,
        ),
    })
    .superRefine((values, context) => {
      const seen = new Set<string>();
      values.pronunciations.forEach((entry, index) => {
        const key = entry.term.trim().toLowerCase();
        if (key !== "" && seen.has(key)) {
          context.addIssue({
            code: "custom",
            path: ["pronunciations", index, "term"],
            message: "This term is already in the list.",
          });
        }
        seen.add(key);
      });
    });

export type BrandFormValues = z.output<ReturnType<typeof brandFormSchema>>;

const textOrNull = (value: string): string | null => {
  const trimmed = value.trim();
  return trimmed === "" ? null : trimmed;
};

export const defaultBrandForm = (): BrandFormValues => {
  const defaults = zBrandProfileCreateRequest.parse({ name: "Brand" });
  const intro = zIntroSpec.parse({});
  const watermark = zWatermark.parse({});
  const endCard = zEndCard.parse({});
  return {
    name: "",
    niche: "",
    audience: "",
    tonePreset: defaults.tonePreset,
    toneNotes: "",
    language: defaults.language,
    palette: { ...defaults.palette },
    headingFont: defaults.headingFont,
    bodyFont: defaults.bodyFont,
    intro: { enabled: intro.enabled, durationMs: intro.durationMs, motion: intro.motion },
    watermark: {
      enabled: watermark.enabled,
      position: watermark.position,
      opacityPercent: watermark.opacityPercent,
      scalePercent: watermark.scalePercent,
    },
    captionStyle: { ...defaults.captionStyle },
    endCard: {
      enabled: endCard.enabled,
      ctaText: "",
      handle: "",
      url: "",
      durationMs: endCard.durationMs,
      showCredits: endCard.showCredits,
    },
    hashtags: "",
    bannedWords: "",
    pronunciations: [],
  };
};

export const profileToForm = (profile: BrandProfile): BrandFormValues => ({
  name: profile.name,
  niche: profile.niche ?? "",
  audience: profile.audience ?? "",
  tonePreset: profile.tonePreset,
  toneNotes: profile.toneNotes ?? "",
  language: profile.language,
  palette: { ...profile.palette },
  headingFont: profile.headingFont,
  bodyFont: profile.bodyFont,
  intro: { ...profile.intro },
  watermark: { ...profile.watermark },
  captionStyle: { ...profile.captionStyle },
  endCard: {
    enabled: profile.endCard.enabled,
    ctaText: profile.endCard.ctaText ?? "",
    handle: profile.endCard.handle ?? "",
    url: profile.endCard.url ?? "",
    durationMs: profile.endCard.durationMs,
    showCredits: profile.endCard.showCredits,
  },
  hashtags: profile.defaultHashtags.map((tag) => `#${tag}`).join(" "),
  bannedWords: profile.bannedWords.join("\n"),
  pronunciations: profile.pronunciations.map((entry) => ({
    term: entry.term,
    spokenAs: entry.spokenAs ?? "",
    ipa: entry.ipa ?? "",
    caseSensitive: entry.caseSensitive,
    wholeWord: entry.wholeWord,
  })),
});

const profileFields = (values: BrandFormValues) => ({
  name: values.name.trim(),
  niche: textOrNull(values.niche),
  audience: textOrNull(values.audience),
  tonePreset: values.tonePreset,
  toneNotes: textOrNull(values.toneNotes),
  language: values.language,
  palette: values.palette,
  headingFont: values.headingFont,
  bodyFont: values.bodyFont,
  intro: values.intro,
  watermark: values.watermark,
  captionStyle: values.captionStyle,
  endCard: {
    enabled: values.endCard.enabled,
    ctaText: textOrNull(values.endCard.ctaText),
    handle: textOrNull(values.endCard.handle),
    url: textOrNull(values.endCard.url),
    durationMs: values.endCard.durationMs,
    showCredits: values.endCard.showCredits,
  },
  defaultHashtags: parseHashtags(values.hashtags),
  bannedWords: [...new Set(splitList(values.bannedWords))],
  pronunciations: values.pronunciations.map((entry) => ({
    term: entry.term.trim(),
    spokenAs: textOrNull(entry.spokenAs),
    ipa: textOrNull(entry.ipa),
    caseSensitive: entry.caseSensitive,
    wholeWord: entry.wholeWord,
  })),
});

export const buildCreateProfileRequest = (
  values: BrandFormValues,
  isDefault: boolean,
): BrandProfileCreateInput =>
  zBrandProfileCreateRequest.parse({ ...profileFields(values), isDefault });

export const buildUpdateProfileRequest = (
  values: BrandFormValues,
  original: BrandProfile,
): BrandProfileUpdateInput | null => {
  const next = profileFields(values);
  const before = profileFields(profileToForm(original));
  const changed = Object.fromEntries(
    Object.entries(next).filter(
      ([key, value]) =>
        JSON.stringify(value) !== JSON.stringify(before[key as keyof typeof before]),
    ),
  );
  return Object.keys(changed).length === 0 ? null : zBrandProfileUpdateRequest.parse(changed);
};

export const logoFileProblem = (file: File, maxBytes: number): string | null => {
  if (!(LOGO_TYPES as readonly string[]).includes(file.type)) {
    return "Choose a PNG or SVG file.";
  }
  if (file.size > maxBytes) {
    return `Choose a logo of ${String(Math.floor(maxBytes / 1024))} KB or less.`;
  }
  return null;
};
