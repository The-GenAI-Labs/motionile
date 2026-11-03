export const adminPublishingPaths = {
  root: "/admin/publishing",
  statistics: "/admin/publishing/statistics",
  specs: "/admin/publishing/specs",
  publication: (publicationId: string) =>
    `/admin/publishing/publications/${publicationId}` as const,
  user: (userId: string) => `/admin/users/${userId}` as const,
} as const;
