export const adminJobsPaths = {
  root: "/admin/jobs",
  contextUsage: "/admin/analytics/context",
  feedback: "/admin/analytics/feedback",
  job: (jobId: string) => `/admin/jobs/${jobId}` as const,
  user: (userId: string) => `/admin/users/${userId}` as const,
} as const;
