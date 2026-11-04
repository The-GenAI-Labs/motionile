import { generationErrorMessage } from "@/features/generation/errors";
import { publishingGuidance } from "@/features/publishing/errors";
import { creditShortfall } from "@/features/publishing/publication-errors";
import { ApiError } from "@/lib/api/api-error";
import { formatCredits } from "@/lib/utils/format";

export const composerGuidance: Readonly<Record<string, string>> = {
  job_not_publishable: "Only a finished video can be published.",
  job_not_found: "We could not find that video.",
  publication_targets_invalid:
    "One of the chosen accounts cannot be used. Reconnect it or remove it from the list.",
  publication_schedule_invalid: "Pick a time in the future that is within the allowed range.",
  publication_not_editable:
    "This publication already started, so it cannot be changed. Reload the page to start a new one.",
  publication_not_publishable:
    "This publication already started or was cancelled. Open it from your publications list.",
  publication_invalid: "Fix the problems listed below, then check again.",
  publication_not_found: "That publication no longer exists. Reload the page to start again.",
  platform_not_article: "That platform does not publish articles.",
  account_needs_reconnect: "Reconnect this account in Connections before publishing.",
  idempotency_request_in_progress:
    "Your previous attempt is still being processed. Try again in a moment.",
  idempotency_key_reused: "This request was already used. Check the publication again.",
  llm_unavailable: "The writing assistant is unavailable right now. Try again in a few minutes.",
  input_refused: "The instructions could not be used. Rephrase them and try again.",
};

export const isRetryableCode = (error: unknown): boolean => {
  const normalized = ApiError.from(error);
  return normalized.isTransient || normalized.code === "idempotency_request_in_progress";
};

export const composerErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "insufficient_credits") {
    const shortfall = creditShortfall(error);
    return shortfall !== null && shortfall > 0
      ? `You need ${formatCredits(shortfall)} more credits to publish this.`
      : "You do not have enough credits to publish this.";
  }
  if (normalized.code === "rate_limited") {
    return `You are going too fast. Wait ${String(normalized.retryAfterSeconds ?? 60)} seconds and try again.`;
  }
  return (
    composerGuidance[normalized.code] ??
    publishingGuidance[normalized.code] ??
    generationErrorMessage(error)
  );
};
