import type { Route } from "next";

export const adminModerationPaths = {
  root: "/admin/moderation",
  report: (reportId: string) => `/admin/moderation/${reportId}` as Route,
} as const;
