import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const memoryGuidance: Readonly<Record<string, string>> = {
  memory_not_found: "This memory no longer exists. Reload the list.",
  memory_limit_reached:
    "You have reached the memory limit. Delete memories you no longer need to add more.",
  memory_duplicate: "You already have a memory that says the same thing.",
  memory_not_proposed: "This suggestion was already handled. Reload the list.",
  memory_not_editable: "Rejected memories cannot be edited. Delete it and add a new one instead.",
  memory_content_too_long: "This memory is too long. Shorten it and try again.",
  memory_content_rejected:
    "This text cannot be saved as a memory. Remove contact details, personal data and anything that reads like an instruction to an AI.",
  content_blocked:
    "This text cannot be saved as a memory. A safety check refused it, so rewrite it as a plain preference or fact.",
  content_held:
    "This memory is waiting for a safety review and cannot be used until it is approved.",
  safety_unavailable: "Safety checks are unavailable right now. Try again in a few minutes.",
  invalid_cursor: "The list changed while you were reading it. Reload it.",
  rate_limited: "You are saving memories too quickly. Wait a moment and try again.",
  forbidden: "Your account is not allowed to do this.",
  validation_failed: "Check the text and try again.",
};

export const memoryErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.code === "rate_limited") {
    return `You are saving memories too quickly. Wait ${String(normalized.retryAfterSeconds ?? 60)} seconds and try again.`;
  }
  return memoryGuidance[normalized.code] ?? authErrorMessage(error);
};
