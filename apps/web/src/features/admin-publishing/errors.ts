import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const NOTHING_CHANGED_MESSAGE = "Change at least one value before saving.";

export const adminPublishingGuidance: Readonly<Record<string, string>> = {
  publication_not_found: "This publication no longer exists. Return to the monitor.",
  publication_target_not_found: "This target no longer exists. Reload the publication.",
  platform_spec_not_found: "This platform specification no longer exists. Reload the list.",
  platform_spec_version_conflict:
    "Someone else changed this specification while you were editing. The list was reloaded; review it and apply your change again.",
  platform_spec_update_empty: NOTHING_CHANGED_MESSAGE,
  platform_spec_invalid:
    "These values are not valid together. Check the limits, then record the official source you verified.",
  target_not_reprocessable:
    "This target cannot be reprocessed now. Only a failed target or one with an unknown outcome can be run again.",
  forbidden: "Your account is not allowed to do this.",
  validation_failed: "Check the values and try again.",
  rate_limited: "Too many requests. Wait a moment and try again.",
};

export const adminPublishingErrorMessage = (error: unknown): string =>
  adminPublishingGuidance[ApiError.from(error).code] ?? authErrorMessage(error);

export const isSpecVersionConflict = (error: unknown): boolean =>
  ApiError.from(error).code === "platform_spec_version_conflict";
