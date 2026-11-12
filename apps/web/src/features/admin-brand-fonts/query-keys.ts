export const adminBrandFontKeys = {
  all: ["admin-brand-fonts"] as const,
  list: () => [...adminBrandFontKeys.all, "list"] as const,
};
