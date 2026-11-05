import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const adminSupportGuidance: Readonly<Record<string, string>> = {
  contact_message_not_found: "This message no longer exists. Return to the inbox.",
  suppression_not_found: "This address is no longer suppressed. Reload the list.",
  suppression_exists: "This address is already suppressed.",
  forbidden: "Your account is not allowed to do this.",
  invalid_cursor: "The list changed while you were reading it. Reload it.",
};

export const adminSupportErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.status === 404 && adminSupportGuidance[normalized.code] === undefined) {
    return "This item no longer exists. Reload the list.";
  }
  return adminSupportGuidance[normalized.code] ?? authErrorMessage(error);
};
