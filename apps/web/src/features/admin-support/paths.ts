import type { Route } from "next";

export const adminSupportPaths = {
  root: "/admin/support",
  suppressions: "/admin/support/suppressions",
  message: (messageId: string) => `/admin/support/${messageId}` as Route,
} as const;
