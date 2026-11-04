import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const adminIntegrationsGuidance: Readonly<Record<string, string>> = {
  mcp_client_not_found: "This client no longer exists. Reload the list.",
  mcp_client_state_conflict: "The client is already in that state. Reload the list.",
  redirect_uri_invalid:
    "One of the redirect addresses is not allowed. Use https, or http on localhost or 127.0.0.1.",
  forbidden: "Your account is not allowed to manage MCP clients.",
  invalid_cursor: "The list changed while you were reading it. Reload it.",
};

export const adminIntegrationsErrorMessage = (error: unknown): string =>
  adminIntegrationsGuidance[ApiError.from(error).code] ?? authErrorMessage(error);
