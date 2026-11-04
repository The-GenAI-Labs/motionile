import type { ClientFilters } from "@/features/admin-integrations/types/admin-integrations.types";

export const adminIntegrationsKeys = {
  all: ["admin-integrations"] as const,
  clients: () => [...adminIntegrationsKeys.all, "clients"] as const,
  clientList: (filters: ClientFilters) => [...adminIntegrationsKeys.clients(), filters] as const,
};
