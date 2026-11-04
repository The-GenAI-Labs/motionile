import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const integrationsGuidance: Readonly<Record<string, string>> = {
  integration_grant_not_found: "This connection no longer exists. Reload the page.",
  api_key_not_found: "This key no longer exists. Reload the page.",
  api_key_expiry_invalid: "Choose an expiry date after today and within one year.",
  daily_credit_limit_too_high: "The daily credit limit is higher than Motionile allows.",
  invalid_cursor: "The list changed while you were reading it. Reload it.",
};

export const integrationsErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "api_key_limit_reached") {
    const maximum = normalized.extensions["maximum"];
    return typeof maximum === "number"
      ? `You can have at most ${String(maximum)} API keys. Revoke one you no longer use first.`
      : "You have reached the maximum number of API keys. Revoke one you no longer use first.";
  }
  return integrationsGuidance[normalized.code] ?? authErrorMessage(error);
};
