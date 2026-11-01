import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const knowledgeGuidance: Readonly<Record<string, string>> = {
  knowledge_source_not_found: "This source no longer exists. Reload the list.",
  knowledge_source_exists: "This page is already in your library.",
  knowledge_source_limit_reached:
    "You have reached the source limit. Delete a source you no longer need to add another.",
  knowledge_source_busy: "This source is still being read. Try again when it has finished.",
  knowledge_source_not_refreshable: "Only web page sources can be refreshed.",
  knowledge_source_not_ready: "This source is not ready yet. Try again when it has finished.",
  knowledge_url_not_allowed:
    "This address cannot be added. Use the public https address of a web page.",
  knowledge_upload_too_large: "This file is too large. Choose a smaller document.",
  knowledge_upload_unsupported:
    "This file is not a supported document. Choose a PDF, DOCX, Markdown or text file.",
  invalid_cursor: "The list changed while you were reading it. Reload it.",
  payload_too_large: "This file is too large. Choose a smaller document.",
  forbidden: "Your account is not allowed to do this.",
  validation_failed: "Check the highlighted fields and try again.",
};

export const knowledgeFailureGuidance: Readonly<Record<string, string>> = {
  url_blocked: "This address is not allowed. Add the public https address of a web page.",
  robots_disallowed: "The site asks automated readers to stay away from this page.",
  fetch_failed: "The page could not be loaded. Check the address and refresh to try again.",
  fetch_timeout: "The page took too long to answer. Refresh to try again.",
  login_wall: "The page needs a sign-in or payment, so Motionile cannot read it.",
  domain_busy: "That site is being read by many people right now. Refresh in a few minutes.",
  content_too_large: "This source is larger than the limits allow. Add a shorter one.",
  unsupported_content: "This content could not be read. Add a PDF, DOCX, Markdown or text file.",
  no_extractable_text: "No readable text was found. Scanned images are not supported.",
  extraction_failed: "The text could not be read. The file may be damaged.",
  extraction_timeout: "Reading the text took too long. Try a smaller source.",
  chunk_limit: "Adding this source would go over your storage limit. Delete another source first.",
  embedding_unavailable: "Indexing the source failed on our side. Refresh or add it again later.",
  document_missing: "The uploaded file could not be read. Upload it again.",
  processing_stalled: "Reading the source took too long and was stopped. Add it again.",
};

export const sourceFailureMessage = (
  errorCode: string | null | undefined,
  serverMessage: string | null | undefined,
): string => {
  if (errorCode === "duplicate_content") {
    return serverMessage ?? "You already have a source with the same text.";
  }
  return (
    (errorCode ? knowledgeFailureGuidance[errorCode] : undefined) ??
    "The source could not be read. Delete it and add it again, or contact support if it keeps happening."
  );
};

export const knowledgeErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.status === 413) {
    return knowledgeGuidance["knowledge_upload_too_large"] ?? authErrorMessage(error);
  }
  if (normalized.code === "rate_limited") {
    return `You are adding sources too quickly. Wait ${String(normalized.retryAfterSeconds ?? 60)} seconds and try again.`;
  }
  return knowledgeGuidance[normalized.code] ?? authErrorMessage(error);
};
