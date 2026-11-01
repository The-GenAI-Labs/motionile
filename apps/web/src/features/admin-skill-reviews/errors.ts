import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const adminSkillReviewGuidance: Readonly<Record<string, string>> = {
  skill_version_not_flagged:
    "This version is no longer flagged, so it cannot be overridden. Reload the queue.",
  skill_version_not_found: "This version no longer exists. Reload the queue.",
  skill_embedding_unavailable:
    "The embedding provider is unavailable, so the version could not be released. Try again shortly.",
  invalid_cursor: "The queue changed while you were reading it. Reload it.",
  forbidden: "Your account is not allowed to review skills.",
  validation_failed: "Enter a reason of 1 to 1,000 characters.",
};

export const adminSkillReviewErrorMessage = (error: unknown): string =>
  adminSkillReviewGuidance[ApiError.from(error).code] ?? authErrorMessage(error);
