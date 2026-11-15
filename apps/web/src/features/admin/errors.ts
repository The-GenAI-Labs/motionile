import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const mfaResetErrorMessages: Readonly<Record<string, string>> = {
  mfa_not_enrolled: "This user has not set up two-step verification, so there is nothing to reset.",
  mfa_self_reset_forbidden:
    "You cannot reset your own two-step verification. Ask another administrator to do it.",
  mfa_reset_forbidden:
    "This user holds privileges that you do not have, so you cannot reset their two-step verification.",
  mfa_enrollment_required:
    "Set up two-step verification on your own account before using admin actions.",
  forbidden: "You do not have permission to reset two-step verification.",
  permission_denied: "You do not have permission to reset two-step verification.",
  not_found: "This user no longer exists.",
};

export const mfaResetErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  return mfaResetErrorMessages[normalized.code] ?? authErrorMessage(normalized);
};
