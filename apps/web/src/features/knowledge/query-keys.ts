export const knowledgeKeys = {
  all: ["knowledge"] as const,
  sources: () => [...knowledgeKeys.all, "sources"] as const,
  sourceList: () => [...knowledgeKeys.sources(), "list"] as const,
  previews: () => [...knowledgeKeys.all, "preview"] as const,
  preview: (sourceId: string, offset: number) =>
    [...knowledgeKeys.previews(), sourceId, offset] as const,
};
