export const integrationsKeys = {
  all: ["integrations"] as const,
  grants: () => [...integrationsKeys.all, "grants"] as const,
  apiKeys: () => [...integrationsKeys.all, "api-keys"] as const,
};
