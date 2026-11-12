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
  content_blocked:
    "Motionile's safety checks refused this content, so nothing was saved or charged. Change the wording or the file and try again.",
  content_held:
    "This needs a safety review before Motionile can use it, so it was not saved. Rephrase it and try again, or wait for the review.",
  safety_unavailable:
    "Motionile's safety checks are unavailable right now, so this could not be processed and nothing was charged. Try again in a few minutes.",
  upload_malware_detected:
    "This file was refused because the malware scan found a threat in it. Upload a different file.",
  upload_too_large_to_scan: "This file is too large for the safety scan. Upload a smaller file.",
  image_uploads_unavailable:
    "Image uploads are turned off until image safety scanning is available. Use a stock or generated image instead, or try again later.",
  policy_likeness:
    "Motionile does not create images of real people, logos, brands or readable text. Describe the scene without them and try again.",
  format_unavailable: "That video type is not available right now. Choose another video type.",
  format_duration_not_allowed:
    "This length is not available for the chosen video type. Pick one of its suggested lengths.",
  format_fields_invalid:
    "Some details for this video type are missing or not valid. Check the highlighted fields.",
  disclosure_required:
    "This video must be labelled as made with AI on this platform, so the label cannot be turned off.",
  rights_attestation_required:
    "Confirm that you own this image or have permission to use it before uploading it.",
  scene_upload_invalid:
    "This file is not an image Motionile can use. Upload a PNG, JPEG or WebP image.",
  scene_upload_too_large: "This image is larger than 10 MB. Upload a smaller image.",
  media_unavailable:
    "Scene images are turned off right now. Your video uses animated layouts instead.",
  stock_unavailable:
    "Stock photo and video search is not available right now. Try again later or upload your own image.",
  stock_item_not_found: "That stock photo or video is no longer available. Pick another one.",
  brand_profile_not_found:
    "That brand profile no longer exists. Choose another profile or make the video without a brand.",
  brand_profile_limit:
    "You already have the most brand profiles allowed. Delete one before you create another.",
  brand_profile_name_taken: "You already have a brand profile with this name. Choose another name.",
  logo_invalid: "This logo could not be used. Upload a PNG or SVG image.",
  logo_too_large: "This logo file is too large. Upload a smaller file.",
  svg_unsafe:
    "This SVG uses features Motionile does not allow, such as scripts, text or links to other files. Export it again with text converted to outlines and try again.",
  palette_contrast_low:
    "Some colours in this palette do not contrast enough to be readable. Adjust the colours marked as too low.",
  font_unavailable: "That font is no longer available. Choose another font.",
  brand_logo_required: "Upload a logo before you turn on the watermark or the logo intro.",
  brand_list_too_long:
    "One of the lists has more entries than allowed. Remove some and save again.",
  pronunciation_duplicate:
    "A word has more than one pronunciation. Keep one pronunciation for each word.",
  pronunciation_preview_unavailable:
    "The pronunciation preview could not be played right now. Try again in a moment.",
};

export const logoReasonMessages: Readonly<Record<string, string>> = {
  logo_type_unsupported: "Upload the logo as a PNG or SVG file.",
  logo_animated: "Animated PNG files cannot be used as a logo. Upload a still image.",
  logo_polyglot:
    "This PNG file contains extra data after the image. Export it again and upload it.",
  logo_dimensions_too_small:
    "This logo is too small. Upload an image at least 16 pixels wide and high.",
  logo_dimensions_too_large:
    "This logo is too large. Upload an image at most 4,096 pixels wide and high.",
  logo_too_complex: "This logo is too complex to prepare in time. Simplify it and try again.",
  logo_empty: "This logo is empty. Upload an image with visible content.",
  svg_script: "This SVG contains a script. Remove it and upload the file again.",
  svg_event_handler: "This SVG contains event handlers. Remove them and upload the file again.",
  svg_foreign_content:
    "This SVG embeds other documents or web content. Remove them and upload the file again.",
  svg_external_reference:
    "This SVG links to files outside itself. Embed everything in the SVG and try again.",
  svg_text_unsupported:
    "This SVG contains text. Convert the text to outlines in your design tool and upload it again.",
  svg_dtd_forbidden: "This SVG declares a document type, which is not allowed. Export it again.",
  svg_compressed: "Compressed SVG files cannot be used. Upload an uncompressed SVG.",
  svg_too_large: "This SVG file is too large. Simplify it and try again.",
  svg_too_complex: "This SVG has too many elements. Simplify it and try again.",
  svg_too_deep: "This SVG is nested too deeply. Simplify it and try again.",
  svg_path_too_long: "This SVG has paths that are too long. Simplify it and try again.",
  svg_attribute_too_long: "This SVG has an attribute that is too long. Simplify it and try again.",
  svg_dimensions_invalid: "This SVG has no usable width and height. Set its size and try again.",
  svg_malformed: "This SVG file is damaged or not valid. Export it again.",
  svg_not_svg: "This file is not an SVG image.",
  svg_empty: "This SVG is empty. Upload a logo with visible shapes.",
};

export const formatFieldIssueMessages: Readonly<Record<string, string>> = {
  format_fields_required: "Fill in the details this video type needs.",
  format_fields_not_allowed: "This video type does not take these details.",
  format_fields_kind_mismatch: "These details belong to a different video type.",
  event_in_past: "Choose a date and time in the future.",
};

export interface FormatFieldProblem {
  field: string;
  message: string;
}

export const formatFieldProblems = (error: unknown): FormatFieldProblem[] => {
  const normalized = ApiError.from(error);
  if (normalized.code !== "format_fields_invalid") {
    return [];
  }
  return normalized.fieldErrors.map((problem) => ({
    field: problem.field,
    message: formatFieldIssueMessages[problem.type] ?? problem.message,
  }));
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

const extensionNumber = (error: ApiError, key: string): number | null => {
  const value = error.extensions[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
};

const safetyMessage = (normalized: ApiError): string | null => {
  if (normalized.code.startsWith("policy_") && normalized.code !== "policy_output_blocked") {
    return (
      generationErrorMessages[normalized.code] ??
      normalized.detail ??
      "Motionile cannot make this request into a video. Change the topic or wording and try again."
    );
  }
  if (normalized.code === "format_duration_not_allowed") {
    const min = extensionNumber(normalized, "minSeconds");
    const max = extensionNumber(normalized, "maxSeconds");
    return min === null || max === null
      ? null
      : `This video type must be between ${String(min)} and ${String(max)} seconds long. Choose a length in that range.`;
  }
  if (normalized.code === "svg_unsafe" || normalized.code === "logo_invalid") {
    const reason = normalized.extensions["reason"];
    return typeof reason === "string" ? (logoReasonMessages[reason] ?? null) : null;
  }
  if (normalized.code === "brand_profile_limit") {
    const limit = extensionNumber(normalized, "limit");
    return limit === null
      ? null
      : `You can have up to ${String(limit)} brand profiles. Delete one before you create another.`;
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
  pin_system_format: "Built-in video types are chosen with the video type option, not pinned.",
  pin_format_limit: "Pin at most one format skill.",
  pin_format_conflict:
    "The pinned format skill is built for a different video type. Choose its video type or unpin it.",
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
  "policy_likeness",
  "policy_output_blocked",
] as const;

const SAFETY_REFUSAL_CODES: ReadonlySet<string> = new Set([
  "content_blocked",
  "safety_review_rejected",
]);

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
  content_blocked:
    "Motionile's safety checks stopped this video while it was being made. Your credits were returned. Change the topic or wording and try again.",
  safety_review_rejected:
    "A safety reviewer found that this video cannot be made. Your credits were returned. Change the topic or wording and try again.",
  safety_review_expired:
    "This video waited too long for a safety review and was stopped. Your credits were returned. Try again.",
  format_unavailable:
    "The video type you picked was turned off before the video started. Your credits were returned. Choose another video type.",
  provenance_failed:
    "The content credentials that mark this video as made with AI could not be added, so it was not delivered. Your credits were returned. Try again.",
  nondeterministic_loop:
    "An animation in this video could not be rendered frame by frame. Your credits were returned. Try again.",
  scene_too_heavy:
    "A 3D or effects scene in this video was too heavy to render. Your credits were returned. Try again or ask for a simpler visual style.",
  webgl_unavailable:
    "The 3D renderer is unavailable right now. Your credits were returned. Try again in a few minutes.",
  shader_timeout:
    "A 3D or effects scene took too long to render. Your credits were returned. Try again or ask for a simpler visual style.",
  runtime_assets_too_large:
    "This video used more animated icons, 3D models and textures than one video may load. Your credits were returned. Try again or ask for a simpler visual style.",
  runtime_asset_integrity:
    "An animated icon, 3D model or texture this video needed could not be loaded. Your credits were returned. Try again in a few minutes.",
};

export const isPolicyRefusal = (code: string | null | undefined): boolean =>
  code !== null &&
  code !== undefined &&
  ((code.startsWith("policy_") && code !== "policy_output_blocked") ||
    SAFETY_REFUSAL_CODES.has(code));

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
  const safety = safetyMessage(normalized);
  if (safety !== null) {
    return safety;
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
