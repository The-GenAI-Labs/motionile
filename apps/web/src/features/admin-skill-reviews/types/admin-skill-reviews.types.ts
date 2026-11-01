import type { zFlaggedVersionView, zOverrideView } from "@motionile/api-contract";
import type { z } from "zod";

export type FlaggedVersion = z.output<typeof zFlaggedVersionView>;
export type OverrideResult = z.output<typeof zOverrideView>;

export interface OverrideInput {
  versionId: string;
  reason: string;
}

export interface ReleasedVersion {
  slug: string;
  version: number;
  activated: boolean;
}
