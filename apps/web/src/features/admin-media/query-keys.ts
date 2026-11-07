export const adminMediaKeys = {
  all: ["admin-media"] as const,
  usage: (days: number) => [...adminMediaKeys.all, "usage", days] as const,
};
