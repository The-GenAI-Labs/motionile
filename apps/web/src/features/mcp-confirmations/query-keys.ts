export const mcpConfirmationKeys = {
  all: ["mcp-confirmations"] as const,
  detail: (token: string) => [...mcpConfirmationKeys.all, token] as const,
};
