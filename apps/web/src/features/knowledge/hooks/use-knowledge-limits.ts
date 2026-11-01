"use client";

import { usePublicSettings } from "@/features/platform/hooks/use-flags";

const positiveInteger = (value: unknown): number | null =>
  typeof value === "number" && Number.isInteger(value) && value > 0 ? value : null;

export const useKnowledgeLimits = () => {
  const settings = usePublicSettings();
  const values = settings.data?.settings ?? {};
  return {
    maxSources: positiveInteger(values["knowledge.max_sources_per_user"]),
    maxUploadBytes: positiveInteger(values["knowledge.max_upload_bytes"]),
  };
};
