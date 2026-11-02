export const skillsPaths = {
  root: "/skills",
  new: "/skills/new",
  import: "/skills/import",
  skill: (skillId: string) => `/skills/${skillId}` as const,
  edit: (skillId: string) => `/skills/${skillId}/edit` as const,
  versions: (skillId: string) => `/skills/${skillId}/versions` as const,
} as const;
