import type { ReportFilters } from "@/features/admin-moderation/types/admin-moderation.types";

export const adminModerationKeys = {
  all: ["admin-moderation"] as const,
  lists: () => [...adminModerationKeys.all, "list"] as const,
  list: (filters: ReportFilters) => [...adminModerationKeys.lists(), filters] as const,
  detail: (reportId: string) => [...adminModerationKeys.all, "detail", reportId] as const,
};
