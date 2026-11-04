export const composerKeys = {
  all: ["publish-composer"] as const,
  platforms: () => [...composerKeys.all, "platforms"] as const,
};
