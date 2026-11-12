export const brandKeys = {
  all: ["brand"] as const,
  profiles: () => [...brandKeys.all, "profiles"] as const,
  list: () => [...brandKeys.profiles(), "list"] as const,
  profile: (profileId: string) => [...brandKeys.profiles(), "detail", profileId] as const,
  fonts: () => [...brandKeys.all, "fonts"] as const,
};
