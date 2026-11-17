"use client";

import { usePublicSettings } from "@/features/platform/hooks/use-flags";
import {
  DEFAULT_UPLOAD_LIMIT_BYTES,
  DEFAULT_UPLOAD_LIMIT_SECONDS,
} from "@/features/studio/schemas/studio.schema";

const positiveInteger = (value: unknown): number | null =>
  typeof value === "number" && Number.isInteger(value) && value > 0 ? value : null;

const nonNegativeInteger = (value: unknown): number | null =>
  typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;

const flag = (value: unknown): boolean | null => (typeof value === "boolean" ? value : null);

export interface StudioSettings {
  loaded: boolean;
  enabled: boolean;
  agentEnabled: boolean;
  agentTurnCredits: number | null;
  uploadMaxBytes: number;
  uploadMaxSeconds: number;
  maxAssetsPerDay: number | null;
  transcriptDailySeconds: number | null;
}

export const useStudioSettings = (): StudioSettings => {
  const settings = usePublicSettings();
  const values = settings.data?.settings ?? {};
  return {
    loaded: settings.data !== undefined,
    enabled: flag(values["studio.enabled"]) ?? true,
    agentEnabled: flag(values["studio.agent_enabled"]) ?? true,
    agentTurnCredits: nonNegativeInteger(values["charging.studio_agent_turn_credits"]),
    uploadMaxBytes:
      positiveInteger(values["studio.upload_max_bytes"]) ?? DEFAULT_UPLOAD_LIMIT_BYTES,
    uploadMaxSeconds:
      positiveInteger(values["studio.upload_max_seconds"]) ?? DEFAULT_UPLOAD_LIMIT_SECONDS,
    maxAssetsPerDay: positiveInteger(values["studio.max_assets_per_user_per_day"]),
    transcriptDailySeconds: positiveInteger(values["studio.transcript_daily_seconds_per_user"]),
  };
};
