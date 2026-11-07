import type { Route } from "next";

export const adminSafetyPaths = {
  root: "/admin/safety",
  review: (reviewId: string) => `/admin/safety/reviews/${reviewId}` as Route,
  statistics: "/admin/safety/statistics",
  settings: "/admin/safety/settings",
  job: (jobId: string) => `/admin/jobs/${jobId}` as Route,
  user: (userId: string) => `/admin/users/${userId}` as Route,
} as const;
