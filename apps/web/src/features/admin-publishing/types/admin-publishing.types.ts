import type {
  zAdminPublicationItem,
  zAdminPublicationView,
  zAdminTargetView,
  zPlatformSpecUpdateRequest,
  zPlatformSpecView,
  zPlatformStatistics,
  zStatisticsView,
} from "@motionile/api-contract";
import type { z } from "zod";

import type { PublicationStatus } from "@/features/publishing/types/publication.types";
import type { Platform } from "@/features/publishing/types/publishing.types";

export type MonitoredPublication = z.output<typeof zAdminPublicationItem>;
export type MonitoredPublicationDetail = z.output<typeof zAdminPublicationView>;
export type MonitoredTarget = z.output<typeof zAdminTargetView>;
export type PlatformSpec = z.output<typeof zPlatformSpecView>;
export type PlatformSpecUpdate = z.output<typeof zPlatformSpecUpdateRequest>;
export type PublishingStatistics = z.output<typeof zStatisticsView>;
export type PlatformStatistics = z.output<typeof zPlatformStatistics>;

export type MonitorProblem = "failed" | "unknown";

export interface MonitorFilters {
  status?: PublicationStatus;
  platform?: Platform;
  problem?: MonitorProblem;
  userId?: string;
}

export interface SpecUpdateInput {
  platform: Platform;
  update: PlatformSpecUpdate;
}
