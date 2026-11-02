import type { AccountListFilters } from "@/features/publishing/types/publishing.types";

export const publishingKeys = {
  all: ["publishing"] as const,
  accounts: () => [...publishingKeys.all, "accounts"] as const,
  accountList: (filters: AccountListFilters) => [...publishingKeys.accounts(), filters] as const,
  selections: () => [...publishingKeys.all, "selection"] as const,
  selection: (selectionId: string) => [...publishingKeys.selections(), selectionId] as const,
};
