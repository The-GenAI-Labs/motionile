import { type StoredOp, zStoredOp } from "@motionile/api-contract";
import { z } from "zod";

import type {
  RevisionResult,
  StudioAsset,
  StudioExport,
  StudioProject,
  StudioProjectSummary,
} from "@/features/studio/types/studio.types";

export const PROJECT_ID = "018f0000-0000-7000-8000-0000000000a1";
export const VIDEO_TRACK_ID = "018f0000-0000-7000-8000-000000000001";
export const AUDIO_TRACK_ID = "018f0000-0000-7000-8000-000000000002";
export const ASSET_ID = "018f0000-0000-7000-8000-000000000010";
export const CLIP_ID = "018f0000-0000-7000-8000-000000000020";
export const SECOND_CLIP_ID = "018f0000-0000-7000-8000-000000000021";
export const EXPORT_ID = "018f0000-0000-7000-8000-0000000000e1";
export const TIMESTAMP = "2026-11-17T10:00:00Z";

export const asset = (overrides: Partial<StudioAsset> = {}): StudioAsset => ({
  id: ASSET_ID,
  kind: "video",
  source: "upload",
  status: "ready",
  label: "Beach footage.mp4",
  durationMs: 10_000,
  width: 1280,
  height: 720,
  hasAudio: true,
  transcript: "none",
  thumbnailCount: 10,
  errorCode: null,
  proxyUrl: "https://media.motionile.test/proxy.mp4?sig=1",
  posterUrl: "https://media.motionile.test/poster.jpg?sig=1",
  thumbnailsUrl: "https://media.motionile.test/thumbnails.jpg?sig=1",
  waveformUrl: "https://media.motionile.test/waveform.json?sig=1",
  createdAt: TIMESTAMP,
  updatedAt: TIMESTAMP,
  ...overrides,
});

export const videoClip = (id: string, startMs: number, durationMs: number) => ({
  id,
  assetId: ASSET_ID,
  kind: "video" as const,
  startMs,
  durationMs,
  inMs: 0,
  speed: 1,
  volume: 1,
  fadeInMs: 0,
  fadeOutMs: 0,
  transitionIn: null,
  transform: null,
  text: null,
  filters: null,
});

export const project = (
  overrides: Partial<StudioProject> = {},
  clips: ReturnType<typeof videoClip>[] = [],
): StudioProject => ({
  id: PROJECT_ID,
  name: "Launch cut",
  aspect: "16:9",
  fps: 30,
  width: 1920,
  height: 1080,
  durationMs: clips.reduce((end, clip) => Math.max(end, clip.startMs + clip.durationMs), 0),
  version: 1,
  canUndo: false,
  canRedo: false,
  mediaExpiresAt: "2026-11-17T11:00:00Z",
  createdAt: TIMESTAMP,
  updatedAt: TIMESTAMP,
  assets: [asset()],
  document: {
    schema: "studio-timeline@1",
    name: "Launch cut",
    fps: 30,
    aspect: "16:9",
    width: 1920,
    height: 1080,
    tracks: [
      {
        id: VIDEO_TRACK_ID,
        kind: "video",
        name: "Video 1",
        muted: false,
        locked: false,
        hidden: false,
        clips,
      },
      {
        id: AUDIO_TRACK_ID,
        kind: "audio",
        name: "Audio 1",
        muted: false,
        locked: false,
        hidden: false,
        clips: [],
      },
    ],
  },
  ...overrides,
});

export const revisionResult = (
  next: StudioProject,
  ops: readonly StoredOp[],
  author: "user" | "agent" = "user",
): RevisionResult => ({
  ops: z.array(zStoredOp).parse(ops),
  project: next,
  revision: {
    number: next.version,
    author,
    kind: "edit",
    summary: "Edited the timeline",
    opCount: ops.length,
    createdAt: TIMESTAMP,
    targetNumber: null,
  },
});

export const summary = (overrides: Partial<StudioProjectSummary> = {}): StudioProjectSummary => ({
  id: PROJECT_ID,
  name: "Launch cut",
  aspect: "16:9",
  fps: 30,
  durationMs: 12_000,
  version: 3,
  createdAt: TIMESTAMP,
  updatedAt: TIMESTAMP,
  ...overrides,
});

export const exportView = (overrides: Partial<StudioExport> = {}): StudioExport => ({
  id: EXPORT_ID,
  projectId: PROJECT_ID,
  projectVersion: 2,
  status: "queued",
  progress: 0,
  resolution: "1080p",
  width: 1920,
  height: 1080,
  durationMs: 12_000,
  creditsEstimated: 5,
  creditsReserved: 5,
  creditsCharged: null,
  aiDisclosure: "ai_assisted",
  contentCredentials: { status: "unsigned", trust: null },
  videoUrl: null,
  errorCode: null,
  errorMessage: null,
  createdAt: TIMESTAMP,
  updatedAt: TIMESTAMP,
  completedAt: null,
  ...overrides,
});

export const publicSettings = (overrides: Record<string, number | boolean> = {}) => ({
  settings: {
    "studio.enabled": true,
    "studio.agent_enabled": true,
    "studio.upload_max_bytes": 62_914_560,
    "studio.upload_max_seconds": 1_800,
    "charging.studio_agent_turn_credits": 2,
    ...overrides,
  },
});
