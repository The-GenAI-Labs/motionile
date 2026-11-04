import { authErrorMessage } from "@/features/auth/errors";
import { consentErrorMessages } from "@/features/oauth-consent/schemas/oauth-consent.schema";
import { ApiError } from "@/lib/api/api-error";

export const oauthConsentGuidance: Readonly<Record<string, string>> = {
  ...consentErrorMessages,
  scope_not_requested:
    "One of the permissions was not requested by the app. Reload the page and try again.",
  daily_credit_limit_too_high: "The daily credit limit is higher than Motionile allows.",
  mcp_client_blocked: "Motionile blocked this app, so it cannot be connected.",
  integration_grant_limit_reached:
    "You have connected the maximum number of apps. Disconnect one in Settings, Integrations, then try again.",
};

export const oauthConsentErrorMessage = (error: unknown): string =>
  oauthConsentGuidance[ApiError.from(error).code] ?? authErrorMessage(error);
