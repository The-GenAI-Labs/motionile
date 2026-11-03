import type { PublicationFilters } from "@/features/publishing/types/publication.types";
import type { AccountListFilters } from "@/features/publishing/types/publishing.types";

export const publishingKeys = {
  all: ["publishing"] as const,
  accounts: () => [...publishingKeys.all, "accounts"] as const,
  accountList: (filters: AccountListFilters) => [...publishingKeys.accounts(), filters] as const,
  accountLimits: (accountId: string) =>
    [...publishingKeys.accounts(), "limits", accountId] as const,
  selections: () => [...publishingKeys.all, "selection"] as const,
  selection: (selectionId: string) => [...publishingKeys.selections(), selectionId] as const,
  platforms: () => [...publishingKeys.all, "platforms"] as const,
  publications: () => [...publishingKeys.all, "publications"] as const,
  publicationLists: () => [...publishingKeys.publications(), "list"] as const,
  publicationList: (filters: PublicationFilters) =>
    [...publishingKeys.publicationLists(), filters] as const,
  publication: (publicationId: string) =>
    [...publishingKeys.publications(), "detail", publicationId] as const,
  deletion: (code: string) => [...publishingKeys.all, "deletion", code] as const,
};
