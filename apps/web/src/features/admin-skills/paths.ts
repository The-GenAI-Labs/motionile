export const adminSkillsPaths = {
  root: "/admin/skills",
  skill: (slug: string) => `/admin/skills/${slug}` as const,
  publicSummary: (slug: string, versionId: string) =>
    `/admin/skills/${slug}/versions/${versionId}/public-summary` as const,
} as const;
