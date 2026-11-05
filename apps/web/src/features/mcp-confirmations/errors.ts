import { authErrorMessage } from "@/features/auth/errors";
import { ApiError } from "@/lib/api/api-error";

export const mcpConfirmationGuidance: Readonly<Record<string, string>> = {
  mcp_confirmation_not_found:
    "This confirmation link has expired, was already used or belongs to another account. Nothing happened. Ask the assistant to try again.",
  mcp_confirmation_scope_missing:
    "The assistant no longer has permission for this action, so nothing happened. Reconnect it with the permission if you want to allow it.",
};

export const mcpConfirmationErrorMessage = (error: unknown): string => {
  const normalized = ApiError.from(error);
  if (normalized.status === 404) {
    return mcpConfirmationGuidance["mcp_confirmation_not_found"] ?? authErrorMessage(error);
  }
  return mcpConfirmationGuidance[normalized.code] ?? authErrorMessage(error);
};
