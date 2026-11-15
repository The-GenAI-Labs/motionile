import { zPlatform } from "@motionile/api-contract";
import { z } from "zod";

import type { AiDisclosure, Aspect } from "@/features/library/types/library.types";
import { composedCaption, type ContentKind, countText } from "@/features/publish-composer/counting";
import { defaultDisclosure, DISCLOSURE_SETTING } from "@/features/publish-composer/disclosure";
import type { PlatformRules, PlatformRulesMap } from "@/features/publish-composer/rules";
import type {
  ArticleFormValue,
  ComposerFormValues,
  CreateRequest,
  SettingValue,
  TargetFormValues,
  TargetSettings,
  UpdateRequest,
} from "@/features/publish-composer/types/composer.types";
import type { Platform, PublishingAccount } from "@/features/publishing/types/publishing.types";

export const MAX_TARGETS = 20;
export const MAX_MASTER_CAPTION_CHARS = 5000;
export const MAX_INSTRUCTION_CHARS = 1000;
export const SCHEDULE_LEAD_MS = 30_000;
export const MAX_CUSTOM_URL_CHARS = 2048;

export const youtubePrivacyOptions = [
  { value: "private", label: "Private" },
  { value: "unlisted", label: "Unlisted" },
  { value: "public", label: "Public" },
] as const;

export const youtubeCategories = [
  { value: "27", label: "Education" },
  { value: "28", label: "Science and technology" },
  { value: "26", label: "How-to and style" },
  { value: "22", label: "People and blogs" },
  { value: "24", label: "Entertainment" },
  { value: "25", label: "News and politics" },
  { value: "1", label: "Film and animation" },
  { value: "10", label: "Music" },
] as const;

export const tiktokPrivacyOptions = [
  { value: "PUBLIC_TO_EVERYONE", label: "Everyone" },
  { value: "MUTUAL_FOLLOW_FRIENDS", label: "Friends" },
  { value: "FOLLOWER_OF_CREATOR", label: "Followers" },
  { value: "SELF_ONLY", label: "Only me" },
] as const;

export const linkedinVisibilityOptions = [
  { value: "PUBLIC", label: "Anyone" },
  { value: "CONNECTIONS", label: "Connections only" },
  { value: "LOGGED_IN", label: "Signed-in LinkedIn members" },
] as const;

export const articleStatusOptions = [
  { value: "draft", label: "Save as a draft" },
  { value: "published", label: "Publish immediately" },
] as const;

export const canonicalModes = [
  { value: "none", label: "No canonical link" },
  { value: "share", label: "The Motionile share page" },
  { value: "custom", label: "My own address" },
] as const;

export const SELF_ONLY = "SELF_ONLY";
export const UI_KEY_PREFIX = "ui_";

export const platformSchema = zPlatform;

const aspectSchema = z.enum(["16:9", "9:16", "1:1"]);

const settingValueSchema: z.ZodType<SettingValue, SettingValue> = z.union([
  z.string(),
  z.number(),
  z.boolean(),
  z.array(z.string()),
  z.null(),
]);

const articleSchema = z.object({
  title: z.string(),
  summary: z.string(),
  markdown: z.string(),
  html: z.string(),
  renderedMarkdown: z.string(),
});

const targetSchema = z.object({
  accountId: z.uuid(),
  platform: platformSchema,
  aspect: aspectSchema,
  title: z.string(),
  caption: z.string(),
  hashtags: z.array(z.string()),
  settings: z.record(z.string(), settingValueSchema),
  article: articleSchema.nullable(),
});

export const instructionSchema = z
  .string()
  .trim()
  .max(MAX_INSTRUCTION_CHARS, `Use at most ${String(MAX_INSTRUCTION_CHARS)} characters.`);

export interface SettingProblem {
  key: string;
  message: string;
}

const text = (value: SettingValue | undefined): string => (typeof value === "string" ? value : "");
const flag = (value: SettingValue | undefined): boolean => value === true;

const requiredMessages: Readonly<Record<string, string>> = {
  privacy_status: "Choose who can watch this video.",
  made_for_kids: "Say whether this video is made for kids. YouTube requires an answer.",
  category_id: "Choose a category.",
  privacy_level: "Choose who can view this video.",
  visibility: "Choose who can see this post.",
  status: "Choose whether to save a draft or publish.",
};

export const controlledSettingKeys: ReadonlySet<string> = new Set([
  ...Object.keys(requiredMessages),
  "brand_content_toggle",
  "canonicalUrl",
]);

const requiredMessage = (name: string): string =>
  requiredMessages[name] ?? `${name} is required for this platform.`;

const isMissing = (value: SettingValue | undefined): boolean =>
  value === undefined ||
  value === null ||
  (typeof value === "string" && value.trim() === "") ||
  (Array.isArray(value) && value.length === 0);

const youtubeProblems = (settings: TargetSettings): SettingProblem[] => {
  const problems: SettingProblem[] = [];
  const privacy = settings["privacy_status"];
  if (!isMissing(privacy) && !youtubePrivacyOptions.some((option) => option.value === privacy)) {
    problems.push({ key: "privacy_status", message: requiredMessage("privacy_status") });
  }
  const category = settings["category_id"];
  if (!isMissing(category) && !/^\d{1,4}$/.test(text(category))) {
    problems.push({ key: "category_id", message: requiredMessage("category_id") });
  }
  return problems;
};

const tiktokProblems = (settings: TargetSettings): SettingProblem[] => {
  const problems: SettingProblem[] = [];
  const privacy = text(settings["privacy_level"]);
  const disclosure = flag(settings["ui_commercial_disclosure"]);
  const own = flag(settings["brand_organic_toggle"]);
  const branded = flag(settings["brand_content_toggle"]);
  if (disclosure && !own && !branded) {
    problems.push({
      key: "brand_content_toggle",
      message: "Choose Your brand, Branded content or both, or turn the disclosure off.",
    });
  }
  if (disclosure && branded && privacy === SELF_ONLY) {
    problems.push({
      key: "privacy_level",
      message: "Branded content cannot be private. Choose another privacy option.",
    });
  }
  return problems;
};

const blogProblems = (settings: TargetSettings): SettingProblem[] => {
  const problems: SettingProblem[] = [];
  const status = settings["status"];
  if (!isMissing(status) && !articleStatusOptions.some((option) => option.value === status)) {
    problems.push({ key: "status", message: requiredMessage("status") });
  }
  const mode = text(settings["ui_canonical_mode"]);
  if (mode === "custom") {
    const address = text(settings["canonicalUrl"]).trim();
    if (!URL.canParse(address) || new URL(address).protocol !== "https:") {
      problems.push({
        key: "canonicalUrl",
        message: "Enter an address that starts with https://.",
      });
    }
  }
  return problems;
};

const linkedinProblems = (settings: TargetSettings): SettingProblem[] => {
  const visibility = settings["visibility"];
  return !isMissing(visibility) &&
    !linkedinVisibilityOptions.some((option) => option.value === visibility)
    ? [{ key: "visibility", message: requiredMessage("visibility") }]
    : [];
};

const valueProblems = (platform: Platform, settings: TargetSettings): SettingProblem[] => {
  switch (platform) {
    case "youtube":
      return youtubeProblems(settings);
    case "tiktok":
      return tiktokProblems(settings);
    case "linkedin":
      return linkedinProblems(settings);
    case "devto":
    case "hashnode":
    case "wordpress":
    case "ghost":
    case "blogger":
      return blogProblems(settings);
    case "instagram":
    case "facebook":
    case "threads":
    case "x":
      return [];
  }
};

export const settingProblems = (
  platform: Platform,
  settings: TargetSettings,
  requiredSettings: readonly string[],
): SettingProblem[] => {
  const missing = requiredSettings
    .filter((name) => isMissing(settings[name]))
    .map((name) => ({ key: name, message: requiredMessage(name) }));
  const reported = new Set(missing.map((problem) => problem.key));
  return [
    ...missing,
    ...valueProblems(platform, settings).filter((problem) => !reported.has(problem.key)),
  ];
};

const defaultSettingsFor = (platform: Platform): TargetSettings => {
  switch (platform) {
    case "youtube":
      return {
        privacy_status: "private",
        made_for_kids: null,
        category_id: "27",
      };
    case "tiktok":
      return {
        privacy_level: "",
        disable_comment: true,
        disable_duet: true,
        disable_stitch: true,
        brand_content_toggle: false,
        brand_organic_toggle: false,
        ui_commercial_disclosure: false,
      };
    case "instagram":
      return { share_to_feed: true, ui_cover_seconds: "" };
    case "facebook":
      return {};
    case "linkedin":
      return { visibility: "PUBLIC" };
    case "threads":
      return { topic_tag: "" };
    case "x":
      return { paid_partnership: false };
    case "devto":
    case "hashnode":
    case "wordpress":
    case "ghost":
    case "blogger":
      return {
        status: "draft",
        embedVideo: true,
        ui_canonical_mode: "none",
        canonicalUrl: "",
        shareAllowIndexing: false,
      };
  }
};

export interface TargetDefaults {
  title: string;
  masterCaption: string;
  availableAspects: readonly Aspect[];
  aiDisclosure: AiDisclosure;
}

export const defaultTarget = (
  account: Pick<PublishingAccount, "id" | "platform">,
  defaults: TargetDefaults,
  rules: PlatformRules,
): TargetFormValues => {
  const preferred = rules.aspects.find((aspect) => defaults.availableAspects.includes(aspect));
  const title =
    rules.titleMax === null
      ? ""
      : Array.from(defaults.title.trim()).slice(0, rules.titleMax).join("");
  return {
    accountId: account.id,
    platform: account.platform,
    aspect: preferred ?? rules.aspects[0] ?? "16:9",
    title,
    caption: rules.kind === "video" ? defaults.masterCaption : "",
    hashtags: [],
    settings: {
      ...defaultSettingsFor(account.platform),
      [DISCLOSURE_SETTING]: defaultDisclosure(account.platform, defaults.aiDisclosure),
    },
    article: null,
  };
};

export const emptyComposerValues = (): ComposerFormValues => ({
  masterCaption: "",
  scheduleMode: "now",
  scheduledLocal: "",
  targets: [],
});

export const scheduledInstant = (local: string): string | null => {
  if (local === "") {
    return null;
  }
  const moment = new Date(local);
  return Number.isNaN(moment.getTime()) ? null : moment.toISOString();
};

const overBy = (used: number, limit: number): string =>
  `${String(used - limit)} over the limit of ${String(limit)}`;

const targetIssues = (
  target: TargetFormValues,
  rules: PlatformRules,
): { path: string; message: string }[] => {
  const issues: { path: string; message: string }[] = [];
  const caption = composedCaption(rules.kind, target.caption, target.hashtags);
  const used = countText(rules.counting, caption);
  if (used > rules.captionMax) {
    issues.push({
      path: "caption",
      message: `The ${rules.captionLabel.toLowerCase()} is ${overBy(used, rules.captionMax)}.`,
    });
  }
  if (rules.titleMax !== null) {
    const title = target.title.trim();
    if (title === "") {
      issues.push({ path: "title", message: `Add a ${rules.titleLabel.toLowerCase()}.` });
    } else if (countText(rules.counting, title) > rules.titleMax) {
      issues.push({
        path: "title",
        message: `The ${rules.titleLabel.toLowerCase()} is ${overBy(countText(rules.counting, title), rules.titleMax)}.`,
      });
    }
  }
  if (rules.hashtagMax !== null && target.hashtags.length > rules.hashtagMax) {
    issues.push({
      path: "hashtags",
      message: `Use at most ${String(rules.hashtagMax)} hashtags.`,
    });
  }
  if (
    rules.kind === "article" &&
    (target.article === null || target.article.markdown.trim() === "")
  ) {
    issues.push({ path: "article", message: "Write or generate the article first." });
  }
  return issues;
};

export const createComposerFormSchema = (rules: PlatformRulesMap) =>
  z
    .object({
      masterCaption: z
        .string()
        .max(
          MAX_MASTER_CAPTION_CHARS,
          `Use at most ${String(MAX_MASTER_CAPTION_CHARS)} characters.`,
        ),
      scheduleMode: z.enum(["now", "later"]),
      scheduledLocal: z.string(),
      targets: z
        .array(targetSchema)
        .min(1, "Choose at least one account to publish to.")
        .max(MAX_TARGETS, `Choose at most ${String(MAX_TARGETS)} accounts.`),
    })
    .superRefine((values, context) => {
      values.targets.forEach((target, index) => {
        const platformRules = rules[target.platform];
        if (platformRules === undefined) {
          context.addIssue({
            code: "custom",
            message: "The limits for this platform could not be loaded. Reload the page.",
            path: ["targets", index, "platform"],
          });
          return;
        }
        for (const issue of targetIssues(target, platformRules)) {
          context.addIssue({
            code: "custom",
            message: issue.message,
            path: ["targets", index, issue.path],
          });
        }
        for (const problem of settingProblems(
          target.platform,
          target.settings,
          platformRules.requiredSettings,
        )) {
          context.addIssue({
            code: "custom",
            message: problem.message,
            path: ["targets", index, "settings", problem.key],
          });
        }
      });
      if (values.scheduleMode === "later") {
        const instant = scheduledInstant(values.scheduledLocal);
        if (instant === null) {
          context.addIssue({
            code: "custom",
            message: "Pick the date and time to publish.",
            path: ["scheduledLocal"],
          });
        } else if (new Date(instant).getTime() <= Date.now() + SCHEDULE_LEAD_MS) {
          context.addIssue({
            code: "custom",
            message: "Pick a time in the future.",
            path: ["scheduledLocal"],
          });
        }
      }
    });

type PayloadValue = Exclude<SettingValue, null>;

export const buildSettings = (
  platform: Platform,
  settings: TargetSettings,
  kind: ContentKind | undefined,
): Record<string, PayloadValue> => {
  const result: Record<string, PayloadValue> = Object.fromEntries(
    Object.entries(settings).flatMap(([key, value]): [string, PayloadValue][] => {
      if (key.startsWith(UI_KEY_PREFIX) || value === null) {
        return [];
      }
      if (typeof value === "string") {
        const trimmed = value.trim();
        return trimmed === "" ? [] : [[key, trimmed]];
      }
      return [[key, value]];
    }),
  );
  if (platform === "instagram") {
    const seconds = Number(text(settings["ui_cover_seconds"]));
    if (
      text(settings["ui_cover_seconds"]).trim() !== "" &&
      Number.isFinite(seconds) &&
      seconds >= 0
    ) {
      result["thumb_offset_ms"] = Math.round(seconds * 1000);
    }
  }
  if (kind === "article") {
    delete result["canonicalUrl"];
    const mode = text(settings["ui_canonical_mode"]);
    if (mode === "share") {
      result["canonicalToShare"] = true;
    }
    if (mode === "custom") {
      result["canonicalUrl"] = text(settings["canonicalUrl"]).trim();
    }
  }
  if (platform === "tiktok" && !flag(settings["ui_commercial_disclosure"])) {
    result["brand_content_toggle"] = false;
    result["brand_organic_toggle"] = false;
  }
  return result;
};

const articlePayload = (article: ArticleFormValue, title: string) => ({
  title: title.trim() === "" ? article.title : title.trim(),
  summary: article.summary,
  markdown: article.markdown,
  html: article.html,
});

export const buildTargetInput = (target: TargetFormValues, rules: PlatformRulesMap) => {
  const platformRules = rules[target.platform];
  const title = target.title.trim();
  const caption = target.caption.trim();
  return {
    accountId: target.accountId,
    aspect: target.aspect,
    title: (platformRules?.titleMax ?? null) === null || title === "" ? null : title,
    caption: caption === "" ? null : caption,
    hashtags: target.hashtags,
    settings: buildSettings(target.platform, target.settings, platformRules?.kind),
    ...(target.article === null ? {} : { article: articlePayload(target.article, target.title) }),
  };
};

export interface RequestContext {
  jobId: string;
  timezone: string;
  rules: PlatformRulesMap;
}

const scheduleOf = (values: ComposerFormValues): string | null =>
  values.scheduleMode === "later" ? scheduledInstant(values.scheduledLocal) : null;

const masterOf = (values: ComposerFormValues): string | null => {
  const trimmed = values.masterCaption.trim();
  return trimmed === "" ? null : trimmed;
};

export const buildCreateRequest = (
  values: ComposerFormValues,
  context: RequestContext,
): CreateRequest => ({
  jobId: context.jobId,
  masterCaption: masterOf(values),
  scheduledAt: scheduleOf(values),
  timezone: context.timezone,
  targets: values.targets.map((target) => buildTargetInput(target, context.rules)),
});

export const buildUpdateRequest = (
  values: ComposerFormValues,
  context: RequestContext,
): UpdateRequest => ({
  masterCaption: masterOf(values),
  scheduledAt: scheduleOf(values),
  timezone: context.timezone,
  targets: values.targets.map((target) => buildTargetInput(target, context.rules)),
});

export const requestFingerprint = (values: ComposerFormValues, context: RequestContext): string =>
  JSON.stringify(buildCreateRequest(values, context));

export const publicationIdSchema = z.uuid();
export const jobIdSchema = z.uuid();
export const idempotencyKeySchema = z.string().regex(/^[\x21-\x7E]{1,255}$/);
