import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const publishingGuidance: Readonly<Record<string, string>> = {
  platform_not_enabled: "Publishing to this platform is not available yet. Check back soon.",
  platform_not_configured:
    "Connecting to this platform is not set up yet. Try again later or contact support.",
  platform_unavailable: "The platform did not answer. Wait a few minutes and try again.",
  connection_kind_mismatch:
    "This platform connects a different way. Reload the page and try again.",
  connection_variant_unknown: "This kind of connection is not available. Reload the page.",
  credential_fields_invalid: "Check the highlighted details and try again.",
  connection_rejected:
    "The platform did not accept this connection. Check the details and permissions and try again.",
  account_not_found: "This account no longer exists. Reload the list.",
  account_limit_reached:
    "You have reached the limit of connected accounts. Disconnect one you no longer use first.",
  account_not_connected: "This account is disconnected. Connect it again to use it.",
  credentials_unreadable: "The saved access could not be read. Reconnect this account.",
  oauth_state_invalid: "The connection request expired. Start the connection again.",
  authorization_url_invalid:
    "The platform sent an address Motionile cannot open safely, so the connection was stopped.",
  oauth_callback_invalid: "The platform did not send back what Motionile needed. Try again.",
  selection_not_found: "The list of accounts expired. Connect the platform again to choose.",
  selection_invalid: "One of the chosen accounts is not available. Choose again.",
  instagram_professional_required:
    "Only Instagram professional accounts can be connected. Switch to a Business or Creator account in Instagram, then try again.",
  unauthenticated: "Your session ended before the connection finished. Sign in and try again.",
  rate_limited: "You are connecting too quickly. Wait a moment and try again.",
  forbidden: "Your account is not allowed to do this.",
  validation_failed: "Check the details and try again.",
  service_unavailable: "The service is temporarily unavailable. Please try again.",
};

export const publishingErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "rate_limited") {
    return `You are connecting too quickly. Wait ${String(normalized.retryAfterSeconds ?? 60)} seconds and try again.`;
  }
  return publishingGuidance[normalized.code] ?? authErrorMessage(error);
};

export const callbackFailureMessage = (code: string | null): string =>
  (code === null ? undefined : publishingGuidance[code]) ??
  "The connection could not be completed. Try again.";
