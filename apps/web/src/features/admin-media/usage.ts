import type { MediaUsageKind } from "@/features/admin-media/types/admin-media.types";

export const USAGE_RANGES = [7, 30, 90] as const;
export const DEFAULT_USAGE_DAYS = 30;

const MICROS_PER_DOLLAR = 1_000_000;

const usdFormat = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

export const formatMicrosUsd = (micros: number): string =>
  usdFormat.format(micros / MICROS_PER_DOLLAR);

export const usageKindLabels = {
  generated_image: "Generated images",
  stock_search: "Stock searches",
} as const satisfies Record<MediaUsageKind, string>;

const providerLabels: Readonly<Record<string, string>> = {
  openai: "OpenAI",
  bfl: "Black Forest Labs",
  gemini: "Google Gemini",
  pexels: "Pexels",
  pixabay: "Pixabay",
  fake: "Fake provider",
};

export const usageProviderLabel = (provider: string): string =>
  providerLabels[provider] ?? provider;
