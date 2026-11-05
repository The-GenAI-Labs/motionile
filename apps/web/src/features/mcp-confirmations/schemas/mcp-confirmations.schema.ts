import { zMcpConfirmationsGetMcpConfirmationPath } from "@motionile/api-contract";

export const confirmationTokenSchema = zMcpConfirmationsGetMcpConfirmationPath.shape.token;

export const confirmationPath = (token: string): string => `/confirm/mcp/${token}`;

export const toolLabels: Readonly<Record<string, string>> = {
  delete_video: "Delete a video",
  publish: "Publish a video",
  add_memory: "Remember something",
};

export const toolLabel = (tool: string): string => toolLabels[tool] ?? "Confirm an action";

export const failureMessages: Readonly<Record<string, string>> = {
  insufficient_credits:
    "You do not have enough credits for this. Buy credits, then ask the assistant to try again.",
  limit_exceeded:
    "This would go over a limit, such as the daily credit limit of this connection. Nothing happened.",
  not_found: "What this action refers to no longer exists. Nothing happened.",
  validation_failed: "The action is no longer valid. Nothing happened. Ask the assistant again.",
  refused: "Motionile could not do this. Nothing happened.",
  rate_limited: "Too many actions in a short time. Wait a moment, then ask the assistant again.",
};
