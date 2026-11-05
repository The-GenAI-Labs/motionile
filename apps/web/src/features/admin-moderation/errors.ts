import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const adminModerationGuidance: Readonly<Record<string, string>> = {
  report_not_found: "This report no longer exists. Return to the queue.",
  report_already_handled: "Someone already handled this report. Reload it to see the outcome.",
  report_action_not_applicable:
    "That action does not apply to this report, for example because it has no share link or the owner is already suspended.",
  forbidden: "Your account is not allowed to moderate content.",
  invalid_cursor: "The queue changed while you were reading it. Reload it.",
};

export const adminModerationErrorMessage = (error: unknown): string =>
  adminModerationGuidance[ApiError.from(error).code] ?? authErrorMessage(error);
