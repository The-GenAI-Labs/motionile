import type { MonitorFilters } from "@/features/admin-publishing/types/admin-publishing.types";

export const adminPublishingKeys = {
  all: ["admin-publishing"] as const,
  lists: () => [...adminPublishingKeys.all, "list"] as const,
  list: (filters: MonitorFilters) => [...adminPublishingKeys.lists(), filters] as const,
  details: () => [...adminPublishingKeys.all, "detail"] as const,
  detail: (publicationId: string) => [...adminPublishingKeys.details(), publicationId] as const,
  specs: () => [...adminPublishingKeys.all, "specs"] as const,
  statistics: (days: number) => [...adminPublishingKeys.all, "statistics", days] as const,
};
