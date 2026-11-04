import { publishingErrorMessage } from "@/features/publishing/errors";
import { ApiError } from "@/lib/api/api-error";
import { formatCredits } from "@/lib/utils/format";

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

export interface CreditAmounts {
  available: number;
  required: number;
  shortfall: number;
}

const wholeNumber = (value: unknown): number | null =>
  typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;

export const insufficientCreditsOf = (error: unknown): CreditAmounts | null => {
  const normalized = ApiError.from(error);
  if (normalized.code !== "insufficient_credits") {
    return null;
  }
  const available = wholeNumber(normalized.extensions["available"]);
  const required = wholeNumber(normalized.extensions["required"]);
  const shortfall = wholeNumber(normalized.extensions["shortfall"]);
  if (available === null || required === null) {
    return null;
  }
  return { available, required, shortfall: shortfall ?? Math.max(0, required - available) };
};

export const creditShortfall = (error: unknown): number | null => {
  const amounts = insufficientCreditsOf(error);
  if (amounts !== null) {
    return amounts.shortfall;
  }
  return wholeNumber(ApiError.from(error).extensions["shortfall"]);
};

export const publicationErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "insufficient_credits") {
    const shortfall = creditShortfall(error);
    return shortfall !== null && shortfall > 0
      ? `You need ${formatCredits(shortfall)} more credits to try this again.`
      : "You do not have enough credits to try this again.";
  }
  return publicationGuidance[normalized.code] ?? publishingErrorMessage(error);
};

export const isMissingPublication = (error: unknown): boolean =>
  ApiError.from(error).code === "publication_not_found";
