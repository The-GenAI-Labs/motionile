import type {
  JobFilters,
  StockProvider,
  StockQuery,
} from "@/features/generation/types/generation.types";

export const generationKeys = {
  all: ["generation"] as const,
  styles: () => [...generationKeys.all, "styles"] as const,
  estimate: (signature: string) => [...generationKeys.all, "estimate", signature] as const,
  jobs: () => [...generationKeys.all, "jobs"] as const,
  list: (filters: JobFilters) => [...generationKeys.jobs(), "list", filters] as const,
  job: (jobId: string) => [...generationKeys.jobs(), "detail", jobId] as const,
  events: (jobId: string) => [...generationKeys.jobs(), "events", jobId] as const,
  storyboard: (jobId: string) => [...generationKeys.jobs(), "storyboard", jobId] as const,
  topicRef: (reference: string) => [...generationKeys.all, "topic-ref", reference] as const,
  formats: () => [...generationKeys.all, "formats"] as const,
  media: (jobId: string) => [...generationKeys.jobs(), "media", jobId] as const,
  stockSearch: (query: StockQuery) => [...generationKeys.all, "stock", "search", query] as const,
  stockItem: (provider: StockProvider, stockId: string) =>
    [...generationKeys.all, "stock", "item", provider, stockId] as const,
  sceneUpload: (assetId: string) => [...generationKeys.all, "scene-upload", assetId] as const,
};
