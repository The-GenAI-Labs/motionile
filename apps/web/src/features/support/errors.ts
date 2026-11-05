import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const contactErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "rate_limited") {
    return "You sent several messages in a short time. Wait a while, or email us directly.";
  }
  if (normalized.code === "validation_failed") {
    return "Check the highlighted fields and send the message again.";
  }
  return authErrorMessage(error);
};
