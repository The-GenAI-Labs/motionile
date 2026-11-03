import { publishingErrorMessage } from "@/features/publishing/errors";
import { ApiError } from "@/lib/api/api-error";

export const publicationGuidance: Readonly<Record<string, string>> = {
  publication_not_found: "This publication does not exist, or it belongs to another account.",
  publication_target_not_found: "This post no longer exists in the publication. Reload the page.",
  publication_not_cancellable:
    "Only a draft or scheduled publication can be cancelled. This one may already have started. Reload to see where it is.",
  target_not_retryable: "This post cannot be retried right now. Reload to see its latest state.",
  target_not_resolvable:
    "The outcome of this post was already settled. Reload to see its latest state.",
  account_not_connected: "The account for this post is disconnected. Connect it again, then retry.",
  platform_not_enabled: "Publishing to this platform is paused. Try again later.",
  idempotency_request_in_progress:
    "This request is already being processed. Wait a moment and check the publication.",
  idempotency_key_reused: "Something went wrong with this request. Reload the page and try again.",
  validation_failed: "Check the link and try again.",
  service_unavailable: "The service is temporarily unavailable. Please try again.",
};

export const publicationErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "insufficient_credits") {
    const shortfall = normalized.extensions["shortfall"];
    return typeof shortfall === "number" && shortfall > 0
      ? `You need ${String(shortfall)} more credits to try this again.`
      : "You do not have enough credits to try this again.";
  }
  return publicationGuidance[normalized.code] ?? publishingErrorMessage(error);
};

export const isMissingPublication = (error: unknown): boolean =>
  ApiError.from(error).code === "publication_not_found";
