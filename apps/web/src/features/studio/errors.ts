import { generationErrorMessage, generationErrorMessages } from "@/features/generation/errors";
import { ApiError } from "@/lib/api/api-error";

export const operationErrorMessages: Readonly<Record<string, string>> = {
  studio_invalid_document: "That change would leave the timeline in a state Motionile cannot save.",
  studio_duplicate_id: "The same clip or track was used twice in one change.",
  studio_limit_exceeded: "A project holds at most 20 tracks, 500 clips and 30 minutes of timeline.",
  studio_track_not_found: "That track no longer exists.",
  studio_clip_not_found: "That clip no longer exists.",
  studio_asset_not_found: "That media is no longer ready in this project.",
  studio_track_locked: "The track is locked. Unlock it before you change its clips.",
  studio_track_kind_mismatch: "That kind of clip cannot go on this track.",
  studio_clip_kind_mismatch: "That media cannot be used for this kind of clip.",
  studio_clip_overlap: "Clips on one track cannot overlap. Move it to a free spot.",
  studio_source_range_exceeded: "The clip would play past the end of its media.",
  studio_trim_out_of_range: "The clip cannot be trimmed that far.",
  studio_split_out_of_range: "Move the playhead inside the clip, away from its edges, to split it.",
  studio_fade_too_long: "The fades are longer than the clip.",
  studio_property_not_applicable: "That setting does not apply to this kind of clip.",
  studio_transition_unsupported: "That transition is not available for this clip.",
  studio_transition_needs_neighbour:
    "A transition needs a clip that ends exactly where this one starts on the same track.",
  studio_transition_too_long: "The transition is longer than one of the two clips.",
  studio_transition_needs_handle:
    "The clip before has no extra media after its end for the transition. Trim it a little shorter first.",
  studio_invalid_track_order: "The track order must list every track once.",
  studio_transcript_unresolved: "The captions could not be worked out.",
  studio_transcript_unavailable: "There is no transcript of speech for that clip.",
  studio_empty_change: "Nothing would change.",
};

export const studioErrorMessages: Readonly<Record<string, string>> = {
  ...operationErrorMessages,
  studio_unavailable: "Motionile Studio is switched off for now. Your projects are kept.",
  studio_agent_unavailable:
    "The Studio assistant is switched off for now. You can still edit by hand.",
  studio_project_not_found: "That project no longer exists.",
  studio_project_limit_reached:
    "You have reached the number of Studio projects you can keep. Delete one to create another.",
  studio_asset_limit_reached:
    "This project holds as many media items as it can. Delete one you no longer use.",
  studio_asset_in_use:
    "This media is used by clips on the timeline. Delete those clips first, then delete the media.",
  studio_asset_not_ready: "This media is still being prepared. Try again when it is ready.",
  studio_job_not_importable:
    "This video cannot be imported yet. Wait until it is complete in the shape of this project.",
  studio_job_not_found: "That video is no longer in your library.",
  studio_daily_asset_limit_reached:
    "You have added as much media as you can today. You can upload or import more tomorrow.",
  studio_asset_failed: "This media could not be prepared. Delete it and try again.",
  studio_asset_stalled:
    "Preparing this media took too long and was stopped. Delete it and add it again.",
  studio_export_failed: "The export failed. Your credits were returned. Try again.",
  studio_export_stalled:
    "The export stopped making progress and was stopped. Your credits were returned. Try again.",
  studio_upload_too_large: "This file is larger than the upload limit. Upload a smaller file.",
  studio_upload_rejected: "This file cannot be used. Upload a different file.",
  studio_upload_unreadable: "This file could not be read. It may be damaged; export it again.",
  studio_upload_format_unsupported: "This file type or codec is not supported.",
  studio_upload_too_long: "This file is longer than the upload limit. Trim it first.",
  studio_upload_resolution_too_large:
    "This video is larger than 4K. Export it at a lower resolution first.",
  studio_version_conflict:
    "The project changed in another tab or by the assistant. Your view was refreshed.",
  studio_nothing_to_undo: "There is nothing to undo.",
  studio_nothing_to_redo: "There is nothing to redo.",
  studio_restore_unavailable:
    "That version uses media that is no longer in the project, so it cannot be restored.",
  studio_project_empty: "Add at least one clip to the timeline before you export.",
  studio_export_in_progress: "An export of this project is already running.",
  studio_export_not_cancellable:
    "The export is already being saved, so it can no longer be cancelled. It will be ready in a moment.",
  studio_export_not_found: "That export no longer exists.",
  studio_agent_budget_exceeded:
    "That request needs more work than one turn allows. Ask for one change at a time.",
  studio_agent_failed:
    "The assistant could not find a valid edit for that. Try describing the change differently.",
  llm_unavailable: "The assistant is unavailable right now. Try again in a few minutes.",
  llm_timeout: "The assistant took too long to answer. Try again.",
  internal_error: "Something went wrong. Nothing was changed or charged.",
  too_many_streams: "Studio is open in too many tabs. Close some of them and reload this page.",
};

const POLICY_MESSAGE =
  "The assistant cannot carry out that request because it is against Motionile's content rules. Nothing was changed or charged.";

const SAFETY_REFUSAL_CODES: ReadonlySet<string> = new Set(["content_blocked", "content_held"]);

const SAFETY_REFUSAL_MESSAGE =
  "Motionile's safety checks refused this text, so the change was not saved. Change the wording and try again.";

export const isSafetyRefusal = (code: string): boolean =>
  code.startsWith("policy_") || SAFETY_REFUSAL_CODES.has(code);

export const operationErrorMessage = (code: string): string =>
  operationErrorMessages[code] ?? "That change cannot be applied.";

export const refusalMessage = (code: string): string => {
  if (isSafetyRefusal(code)) {
    return generationErrorMessages[code] ?? SAFETY_REFUSAL_MESSAGE;
  }
  return studioErrorMessages[code] ?? operationErrorMessage(code);
};

const dailyAssetLimitMessage = (error: ApiError): string | null => {
  const limit = error.extensions["limit"];
  return typeof limit === "number"
    ? `You can add up to ${limit.toString()} media items a day, uploads and imports together, and today's are used up. You can add more tomorrow.`
    : null;
};

export const studioErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.kind !== "http" && normalized.detail !== null) {
    return normalized.detail;
  }
  if (normalized.code === "insufficient_credits") {
    return generationErrorMessage(error);
  }
  if (normalized.code === "studio_daily_asset_limit_reached") {
    return dailyAssetLimitMessage(normalized) ?? studioErrorMessages[normalized.code] ?? "";
  }
  return studioErrorMessages[normalized.code] ?? generationErrorMessage(error);
};

export const failureCodeMessage = (code: string | null | undefined, fallback: string): string =>
  (code === null || code === undefined ? undefined : studioErrorMessages[code]) ??
  (code === null || code === undefined ? undefined : generationErrorMessages[code]) ??
  fallback;

export const agentFailureMessage = (code: string, message: string): string => {
  if (code.startsWith("policy_")) {
    return POLICY_MESSAGE;
  }
  if (code === "insufficient_credits") {
    return "You do not have enough credits for an assistant turn. Nothing was charged.";
  }
  return (
    studioErrorMessages[code] ??
    generationErrorMessages[code] ??
    (message === "" ? "The assistant could not make that change." : message)
  );
};
