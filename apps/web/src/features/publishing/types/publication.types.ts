import type {
  zErrorClass,
  zPlatformView,
  zPublicationItemView,
  zPublicationStatus,
  zPublicationSummaryView,
  zPublicationView,
  zTargetResolveRequest,
  zTargetStatus,
  zTargetView,
} from "@motionile/api-contract";
import type { z } from "zod";

export type Publication = z.output<typeof zPublicationView>;
export type PublicationTarget = z.output<typeof zTargetView>;
export type PublicationItem = z.output<typeof zPublicationItemView>;
export type PublicationSummary = z.output<typeof zPublicationSummaryView>;
export type PublicationStatus = z.output<typeof zPublicationStatus>;
export type TargetStatus = z.output<typeof zTargetStatus>;
export type ErrorClass = z.output<typeof zErrorClass>;
export type PlatformAvailability = z.output<typeof zPlatformView>;
export type ResolveRequest = z.output<typeof zTargetResolveRequest>;

export type ChipStatus = TargetStatus | "waiting";
export type PublicationConnection = "connecting" | "live" | "reconnecting" | "polling";

export interface PublicationEvent {
  type: string;
  publicationId: string;
  publicationStatus: PublicationStatus;
  at: string;
  targetId: string | null;
  targetStatus: TargetStatus | null;
  platform: string | null;
  detail: Readonly<Record<string, string | number | null>>;
}

export interface PublicationFilters {
  status?: PublicationStatus;
  jobId?: string;
}

export interface TargetActionInput {
  publicationId: string;
  targetId: string;
  idempotencyKey: string;
}

export interface ResolveActionInput extends TargetActionInput {
  request: ResolveRequest;
}

export interface PublicationStreamHandlers {
  signal: AbortSignal;
  onState: (state: PublicationConnection) => void;
  onSnapshot: (publication: Publication) => void;
  onEvent: (event: PublicationEvent) => void;
}
