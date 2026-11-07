import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const adminSafetyGuidance: Readonly<Record<string, string>> = {
  safety_review_not_found: "This review no longer exists. Return to the queue.",
  safety_review_already_resolved:
    "Someone already resolved this review differently. Reload it to see the outcome.",
  safety_review_restricted:
    "This review is restricted. Only holders of the safety settings permission can resolve it.",
  safety_settings_actor_required: "Sign in again to change the safety settings.",
  setting_version_conflict:
    "Someone changed these settings since you opened them. The latest values were loaded; check them and save again.",
  setting_value_invalid:
    "One of the values is not allowed here. Production never relaxes the child-safety and malware checks.",
  forbidden: "Your account is not allowed to review safety decisions.",
  invalid_cursor: "The queue changed while you were reading it. Reload it.",
};

export const adminSafetyErrorMessage = (error: unknown): string =>
  adminSafetyGuidance[ApiError.from(error).code] ?? authErrorMessage(error);

export const isVersionConflict = (error: unknown): boolean =>
  ApiError.from(error).code === "setting_version_conflict";
