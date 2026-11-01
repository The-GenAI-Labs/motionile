import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const skillGuidance: Readonly<Record<string, string>> = {
  skill_not_found: "This skill no longer exists. Return to your skills.",
  skill_version_not_found: "This version no longer exists. Reload the version list.",
  skill_version_not_passed: "Only a version that passed the safety scan can be made current.",
  skill_not_ready: "This skill has no version that passed the safety scan yet.",
  skill_slug_taken: "You already have a skill with this name. Choose another name.",
  skill_limit_reached:
    "You have reached the number of skills you can keep. Delete one to add another.",
  skill_name_immutable: "The name of a skill cannot change after it is created.",
  skill_invalid: "The skill has problems that must be fixed before it can be saved.",
  skill_upload_too_large: "This archive is too large. Skills are at most 5 MB.",
  payload_too_large: "This archive is too large. Skills are at most 5 MB.",
  skill_version_not_flagged: "This version is no longer flagged. Reload the queue.",
  skill_embedding_unavailable:
    "The embedding provider is unavailable, so the description could not be indexed. Try again shortly.",
  forbidden: "Your account is not allowed to do this.",
  validation_failed: "Check the highlighted fields and try again.",
  invalid_cursor: "The list changed while you were reading it. Reload it.",
};

export const skillErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.status === 413) {
    return skillGuidance["skill_upload_too_large"] ?? authErrorMessage(error);
  }
  return skillGuidance[normalized.code] ?? authErrorMessage(error);
};

export const skillFieldErrors = (error: unknown): readonly string[] =>
  ApiError.from(error).fieldErrors.map((item) => item.message);
