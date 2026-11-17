import type {
  zAssetView,
  zExportEstimateView,
  zExportResolution,
  zExportView,
  zProjectSummaryView,
  zProjectView,
  zRevisionResultView,
  zStudioRevisionView,
} from "@motionile/api-contract";
import type { z } from "zod";

import type { AspectName, TimelineFps } from "@/features/studio/lib/document";

export type StudioProject = z.output<typeof zProjectView>;
export type StudioProjectSummary = z.output<typeof zProjectSummaryView>;
export type StudioAsset = z.output<typeof zAssetView>;
export type StudioExport = z.output<typeof zExportView>;
export type ExportEstimate = z.output<typeof zExportEstimateView>;
export type ExportResolution = z.output<typeof zExportResolution>;
export type RevisionResult = z.output<typeof zRevisionResultView>;
export type StudioRevision = z.output<typeof zStudioRevisionView>;

export type StreamConnection = "connecting" | "live" | "reconnecting" | "polling";

export interface CreateProjectInput {
  name: string;
  aspect: AspectName;
  fps: TimelineFps;
}

export interface RenameProjectInput {
  projectId: string;
  name: string;
  baseVersion: number;
}

export interface UploadProgress {
  loaded: number;
  total: number;
}

export type UploadProgressHandler = (progress: UploadProgress) => void;

export type AssetStreamEvent =
  | { type: "snapshot"; assets: StudioAsset[] }
  | { type: "asset"; asset: StudioAsset }
  | { type: "asset_removed"; assetId: string };

export interface ExportStreamEvent {
  type: "snapshot" | "progress";
  view: StudioExport;
}

export interface AgentTurnStarted {
  type: "turn.started";
  turnId: string;
  creditsReserved: number;
}

export interface AgentTurnCompleted {
  type: "turn.completed";
  turnId: string;
  reply: string;
  summary: string;
  creditsCharged: number;
  steps: number;
  result: RevisionResult | null;
}

export interface AgentTurnFailed {
  type: "turn.failed";
  turnId: string;
  code: string;
  message: string;
}

export type AgentTurnEvent = AgentTurnStarted | AgentTurnCompleted | AgentTurnFailed;

export interface AgentTurnHandlers {
  signal: AbortSignal;
  onEvent: (event: AgentTurnEvent) => void;
}

export interface ChatMessage {
  id: string;
  role: "user" | "agent";
  text: string;
  status: "pending" | "done" | "failed";
  summary?: string;
  steps?: number;
  creditsReserved?: number;
  creditsCharged?: number;
  revisionNumber?: number;
  errorCode?: string;
}
