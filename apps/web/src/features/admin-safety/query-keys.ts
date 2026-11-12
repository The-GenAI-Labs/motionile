import type { ReviewFilters } from "@/features/admin-safety/types/admin-safety.types";

export const adminSafetyKeys = {
  all: ["admin-safety"] as const,
  reviews: () => [...adminSafetyKeys.all, "reviews"] as const,
  list: (filters: ReviewFilters) => [...adminSafetyKeys.reviews(), "list", filters] as const,
  review: (reviewId: string) => [...adminSafetyKeys.reviews(), "detail", reviewId] as const,
  statistics: (days: number) => [...adminSafetyKeys.all, "statistics", days] as const,
  settings: () => [...adminSafetyKeys.all, "settings"] as const,
};
