import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";
import { formatDateTime } from "@/lib/utils/format";

export const generationErrorMessages: Readonly<Record<string, string>> = {
  insufficient_credits: "You do not have enough credits for this video.",
  too_many_active_jobs:
    "You already have the maximum number of videos in progress. Wait for one to finish or cancel it first.",
  topic_not_found: "That topic is no longer available. Pick another topic or describe your own.",
  style_not_found: "That style is no longer available. Choose another style.",
  language_not_supported: "That language is not available. Choose another language.",
  aspect_not_allowed: "One of the chosen aspect ratios is not available right now.",
  job_options_invalid: "Some of the options are not valid. Check them and try again.",
  voice_not_found: "That voice no longer exists. Choose another voice.",
  voice_not_available: "That voice is not ready yet. Choose another voice.",
  music_track_not_found: "That music track no longer exists.",
  music_track_unavailable: "That music track is not available right now.",
  job_not_found: "We could not find that video.",
  storyboard_not_found: "There is no storyboard for this video yet.",
  storyboard_not_editable: "The storyboard can only be changed while it waits for your review.",
  storyboard_version_conflict:
    "The storyboard changed since you opened it. Reload it to continue editing.",
  storyboard_invalid: "The storyboard has problems. Fix the highlighted scenes and save again.",
  job_not_cancellable: "This video can no longer be cancelled.",
  job_not_deletable: "This video cannot be deleted while it is being made.",
  job_not_revisable: "Only a finished video can be revised.",
  job_not_shareable: "Only a finished video can be shared.",
  share_not_found: "That share link no longer exists.",
  preview_not_shareable:
    "A preview made with Try it cannot be shared. Make a full video to share it.",
  preview_voice_not_allowed:
    "Previews use a built-in voice. Choose a built-in voice and try again.",
  share_rendition_not_found: "That version of the video is not available to share.",
  knowledge_source_not_found:
    "One of the chosen sources no longer exists. Remove it from the list and try again.",
  knowledge_source_not_ready:
    "One of the chosen sources is still being read. Wait until it is ready or remove it.",
  pinned_skills_unfit: "The pinned skills cannot be used for this video. Change your selection.",
  feedback_not_allowed: "You can leave feedback once the video has finished.",
  feedback_not_found: "There is no feedback for this video yet.",
  skill_not_ready: "This skill has no version that passed the safety scan yet.",
  idempotency_request_in_progress:
    "Your previous attempt is still being processed. Try again in a moment.",
  idempotency_key_reused: "This request was already used. Start the action again.",
  account_limited:
    "New videos are paused on this account for a while because of unusual activity. Videos you already made stay available. Contact support if you think this is a mistake.",
  generation_paused:
    "Motionile reached its capacity for today, so new videos are paused. Videos that are already running will finish. Try again later.",
  daily_job_limit_reached:
    "You started the most videos allowed in one day. You can start more tomorrow.",
  daily_credit_limit_reached:
    "This video would take you over the credits you can spend in one day. You can spend more tomorrow.",
  share_blocked:
    "A moderator disabled the public link of this video, so it cannot be shared again until the review is lifted. Contact support if you think this is a mistake.",
};

const extensionTime = (error: ApiError, key: string): string | null => {
  const value = error.extensions[key];
  if (typeof value !== "string" || Number.isNaN(Date.parse(value))) {
    return null;
  }
  return formatDateTime(value);
};

const admissionMessage = (normalized: ApiError): string | null => {
  if (normalized.code === "account_limited") {
    const until = extensionTime(normalized, "limitedUntil");
    return until === null
      ? null
      : `New videos are paused on this account until ${until} because of unusual activity. Videos you already made stay available. Contact support if you think this is a mistake.`;
  }
  if (normalized.code === "generation_paused") {
    const resumes = extensionTime(normalized, "resumesAt");
    return resumes === null
      ? null
      : `Motionile reached its capacity for today, so new videos are paused. Videos that are already running will finish. Try again after ${resumes}.`;
  }
  if (normalized.code === "daily_job_limit_reached") {
    const resets = extensionTime(normalized, "resetsAt");
    return resets === null
      ? null
      : `You started the most videos allowed in one day. You can start more after ${resets}.`;
  }
  if (normalized.code === "daily_credit_limit_reached") {
    const resets = extensionTime(normalized, "resetsAt");
    const remaining = normalized.extensions["remaining"];
    const left =
      typeof remaining === "number" ? ` You have ${String(remaining)} credits left today.` : "";
    return resets === null
      ? null
      : `This video would take you over the credits you can spend in one day.${left} You can spend more after ${resets}.`;
  }
  return null;
};

export const pinnedSkillReasonMessages: Readonly<Record<string, string>> = {
  pin_not_found: "One of the pinned skills no longer exists. Remove it and try again.",
  pin_disabled: "One of the pinned skills is turned off. Turn it on or unpin it.",
  pin_not_ready: "One of the pinned skills has no version that passed the safety scan yet.",
  pin_duplicate: "A skill is pinned more than once.",
  pin_system_style: "Built-in styles are chosen with the style option, not pinned.",
  pin_style_limit: "Pin at most one style skill.",
  pin_visual_limit: "Pin at most three visual skills.",
  pin_domain_limit: "Pin at most two domain skills.",
  pin_token_budget: "The pinned skills are too long to be used together. Unpin one.",
  pin_style_conflict: "The chosen style differs from the pinned style skill.",
  preview_needs_own_skill: "A preview needs one of your own skills.",
};

export const policyRefusalCodes = [
  "policy_weapons",
  "policy_malware",
  "policy_self_harm",
  "policy_abuse",
  "policy_sexual_content",
  "policy_harassment",
  "policy_political_persuasion",
  "policy_personal_data",
  "policy_prompt_injection",
  "policy_prompt_extraction",
  "policy_unsupported_request",
  "policy_output_blocked",
] as const;

export const failureGuidance: Readonly<Record<string, string>> = {
  policy_output_blocked:
    "The video could not be completed safely. Your credits were returned. Try rephrasing your request.",
  llm_unavailable:
    "The writing assistant is unavailable right now. Your credits were returned. Try again in a few minutes.",
  model_output_invalid:
    "The assistant could not produce a usable storyboard. Your credits were returned. Try again or rephrase your request.",
  budget_exceeded:
    "This video needed more work than one video may use. Your credits were returned. Try a shorter video or a simpler topic.",
  tts_failed:
    "Narration could not be recorded. Your credits were returned. Try again or choose another voice.",
  no_style_skill: "The chosen style is no longer available. Pick another style and try again.",
  composition_invalid:
    "The scenes could not be assembled into a video. Your credits were returned. Try again.",
  approval_expired:
    "The storyboard waited too long for review and the video was cancelled. Your credits were returned.",
  stalled: "The video stopped making progress and was stopped. Your credits were returned.",
  user_cancelled: "You cancelled this video. Your credits were returned.",
  pinned_skill_unavailable:
    "A pinned skill was removed, turned off or changed before the video started. Your credits were returned.",
  pinned_skills_unfit:
    "The pinned skills no longer fit together. Your credits were returned. Review your pinned skills and try again.",
  context_isolation_violation:
    "The video was stopped because a source did not belong to your account. Your credits were returned.",
};

export const isPolicyRefusal = (code: string | null | undefined): boolean =>
  code !== null &&
  code !== undefined &&
  code.startsWith("policy_") &&
  code !== "policy_output_blocked";

export interface PinnedSkillsFailure {
  reason: string;
  skillId: string | null;
}

export const pinnedSkillsFailure = (error: unknown): PinnedSkillsFailure | null => {
  const normalized = ApiError.from(error);
  if (normalized.code !== "pinned_skills_unfit") {
    return null;
  }
  const reason = normalized.extensions["reason"];
  const skillId = normalized.extensions["skillId"];
  return {
    reason: typeof reason === "string" ? reason : "unknown",
    skillId: typeof skillId === "string" ? skillId : null,
  };
};

export const isSourceFailure = (error: unknown): boolean => {
  if (error === null || error === undefined) {
    return false;
  }
  const { code } = ApiError.from(error);
  return code === "knowledge_source_not_found" || code === "knowledge_source_not_ready";
};

export const generationErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "pinned_skills_unfit") {
    const failure = pinnedSkillsFailure(error);
    return (
      (failure === null ? undefined : pinnedSkillReasonMessages[failure.reason]) ??
      generationErrorMessages["pinned_skills_unfit"] ??
      ""
    );
  }
  if (normalized.code === "input_refused") {
    return (
      normalized.detail ??
      "Motionile could not use this request. Describe the topic you want explained and try again."
    );
  }
  if (normalized.code === "insufficient_credits") {
    const shortfall = normalized.extensions["shortfall"];
    return typeof shortfall === "number" && shortfall > 0
      ? `You need ${String(shortfall)} more credits for this video.`
      : (generationErrorMessages["insufficient_credits"] ?? "");
  }
  const admission = admissionMessage(normalized);
  if (admission !== null) {
    return admission;
  }
  if (normalized.code === "too_many_active_jobs") {
    const limit = normalized.extensions["limit"];
    return typeof limit === "number"
      ? `You can have ${String(limit)} videos in progress at once. Wait for one to finish or cancel it first.`
      : (generationErrorMessages["too_many_active_jobs"] ?? "");
  }
  return generationErrorMessages[normalized.code] ?? authErrorMessage(error);
};

export interface FailureExplanation {
  title: string;
  message: string;
  refusal: boolean;
}

export const explainFailure = (
  status: "failed" | "cancelled",
  code: string | null,
  title: string | null,
  message: string | null,
): FailureExplanation => {
  if (status === "cancelled") {
    return {
      title: "Video cancelled",
      message:
        message ??
        (code === null ? undefined : failureGuidance[code]) ??
        "This video was cancelled. Your credits were returned.",
      refusal: false,
    };
  }
  const refusal = isPolicyRefusal(code);
  return {
    title: title ?? (refusal ? "Request not supported" : "The video could not be made"),
    message:
      message ??
      (code === null ? undefined : failureGuidance[code]) ??
      "Something went wrong while making this video. Your credits were returned.",
    refusal,
  };
};

export const isRetryableSubmitError = (error: unknown): boolean => {
  const normalized = ApiError.from(error);
  return normalized.isTransient || normalized.code === "idempotency_request_in_progress";
};
