import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const reportGuidance: Readonly<Record<string, string>> = {
  turnstile_required: "Complete the security check, then send the report again.",
  turnstile_failed: "The security check failed. Try it again, then send the report.",
  validation_failed: "Check the reason and details, then send the report again.",
};

export const reportErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "rate_limited") {
    return "You sent several reports in a short time. Wait a while before sending another.";
  }
  return reportGuidance[normalized.code] ?? authErrorMessage(error);
};

export const needsTurnstile = (error: unknown): boolean => {
  const { code } = ApiError.from(error);
  return code === "turnstile_required" || code === "turnstile_failed";
};
