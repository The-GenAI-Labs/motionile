import {
  zAgentTurnCreateRequest,
  zAspectName,
  zAssetView,
  zExportResolution,
  zExportView,
  zRevisionResultView,
  zTimelineFps,
} from "@motionile/api-contract";
import { z } from "zod";

import type { SseFrame } from "@/features/admin-render/sse";
import { MAX_NAME_CHARS } from "@/features/studio/lib/document";
import type {
  AgentTurnEvent,
  AssetStreamEvent,
  ExportStreamEvent,
  StudioAsset,
  StudioExport,
} from "@/features/studio/types/studio.types";

export const PROJECTS_PAGE_SIZE = 24;
export const REVISIONS_PAGE_SIZE = 20;
export const EXPORTS_PAGE_SIZE = 10;
export const MAX_MESSAGE_CHARS = 2_000;
export const DEFAULT_UPLOAD_LIMIT_BYTES = 60 * 1024 * 1024;
export const DEFAULT_UPLOAD_LIMIT_SECONDS = 1_800;
export const UPLOAD_ACCEPT =
  "video/mp4,video/quicktime,video/webm,video/x-matroska,video/3gpp,audio/mp4,audio/mpeg,audio/wav,audio/x-wav,.mp4,.mov,.mkv,.webm,.3gp,.m4a,.mp3,.wav";
export const UPLOAD_FORMAT_LABEL = "MP4, MOV, MKV, WebM, 3GP, M4A, MP3 or WAV";
export const ASSET_DRAG_TYPE = "application/x-motionile-studio-asset";
export const ASPECT_OPTIONS = ["16:9", "9:16", "1:1"] as const;
export const FPS_OPTIONS = [24, 25, 30, 60] as const;
export const RESOLUTION_OPTIONS = ["720p", "1080p"] as const;

export const aspectLabels = {
  "16:9": "Landscape 16:9",
  "9:16": "Vertical 9:16",
  "1:1": "Square 1:1",
} as const satisfies Record<(typeof ASPECT_OPTIONS)[number], string>;

const nameField = z
  .string()
  .trim()
  .min(1, "Give the project a name.")
  .max(MAX_NAME_CHARS, `Use at most ${MAX_NAME_CHARS.toString()} characters.`);

export const createProjectFormSchema = z.object({
  name: nameField,
  aspect: zAspectName,
  fps: z.enum(["24", "25", "30", "60"]),
});

export type CreateProjectFormValues = z.input<typeof createProjectFormSchema>;

export const fpsFromForm = (value: CreateProjectFormValues["fps"]) =>
  zTimelineFps.parse(Number(value));

export const renameFormSchema = z.object({ name: nameField });

export type RenameFormValues = z.input<typeof renameFormSchema>;

export const chatFormSchema = z.object({
  message: z
    .string()
    .trim()
    .min(1, "Write what you would like to change.")
    .max(MAX_MESSAGE_CHARS, `Use at most ${MAX_MESSAGE_CHARS.toLocaleString("en")} characters.`),
});

export type ChatFormValues = z.input<typeof chatFormSchema>;

export const agentTurnRequestSchema = zAgentTurnCreateRequest;

export const exportFormSchema = z.object({ resolution: zExportResolution });

export type ExportFormValues = z.input<typeof exportFormSchema>;

const assetsSnapshotSchema = z.object({ assets: z.array(zAssetView) });
const assetRemovedSchema = z.object({ assetId: z.uuid() });

const parseJson = (data: string): unknown => {
  try {
    return JSON.parse(data) as unknown;
  } catch {
    return undefined;
  }
};

export const parseAssetEvent = (frame: SseFrame): AssetStreamEvent | null => {
  const payload = parseJson(frame.data);
  if (frame.event === "snapshot") {
    const parsed = assetsSnapshotSchema.safeParse(payload);
    return parsed.success ? { type: "snapshot", assets: parsed.data.assets } : null;
  }
  if (frame.event === "asset") {
    const parsed = zAssetView.safeParse(payload);
    return parsed.success ? { type: "asset", asset: parsed.data } : null;
  }
  if (frame.event === "asset_removed") {
    const parsed = assetRemovedSchema.safeParse(payload);
    return parsed.success ? { type: "asset_removed", assetId: parsed.data.assetId } : null;
  }
  return null;
};

export const parseExportEvent = (frame: SseFrame): ExportStreamEvent | null => {
  if (frame.event !== "snapshot" && frame.event !== "progress") {
    return null;
  }
  const parsed = zExportView.safeParse(parseJson(frame.data));
  return parsed.success ? { type: frame.event, view: parsed.data } : null;
};

const turnStartedSchema = z.object({ turnId: z.uuid(), creditsReserved: z.int().min(0) });
const turnCompletedSchema = z.object({
  turnId: z.uuid(),
  reply: z.string(),
  summary: z.string(),
  creditsCharged: z.int().min(0),
  steps: z.int().min(0),
  result: zRevisionResultView.nullable(),
});
const turnFailedSchema = z.object({ turnId: z.uuid(), code: z.string(), message: z.string() });

export const parseAgentEvent = (frame: SseFrame): AgentTurnEvent | null => {
  const payload = parseJson(frame.data);
  if (frame.event === "turn.started") {
    const parsed = turnStartedSchema.safeParse(payload);
    return parsed.success ? { type: "turn.started", ...parsed.data } : null;
  }
  if (frame.event === "turn.completed") {
    const parsed = turnCompletedSchema.safeParse(payload);
    return parsed.success ? { type: "turn.completed", ...parsed.data } : null;
  }
  if (frame.event === "turn.failed") {
    const parsed = turnFailedSchema.safeParse(payload);
    return parsed.success ? { type: "turn.failed", ...parsed.data } : null;
  }
  return null;
};

const ACTIVE_EXPORT_STATUSES: ReadonlySet<StudioExport["status"]> = new Set([
  "queued",
  "preparing",
  "encoding",
  "signing",
  "storing",
]);

type ExportState = Pick<StudioExport, "status" | "deliveredAt">;

export const isExportFinishing = (view: ExportState): boolean =>
  view.status === "completed" && (view.deliveredAt === null || view.deliveredAt === undefined);

export const isExportActive = (view: ExportState): boolean =>
  ACTIVE_EXPORT_STATUSES.has(view.status) || isExportFinishing(view);

export const isExportCancellable = (view: ExportState): boolean =>
  ACTIVE_EXPORT_STATUSES.has(view.status) && view.status !== "storing";

export const exportStatusLabel = (view: ExportState): string =>
  isExportFinishing(view) ? "Finishing" : exportStatusLabels[view.status];

export const exportStatusLabels = {
  queued: "Queued",
  preparing: "Preparing",
  encoding: "Encoding",
  signing: "Signing",
  storing: "Saving",
  completed: "Ready",
  failed: "Failed",
  cancelled: "Cancelled",
} as const satisfies Record<StudioExport["status"], string>;

export const assetStatusLabels = {
  pending: "Processing",
  processing: "Processing",
  ready: "Ready",
  failed: "Failed",
} as const satisfies Record<StudioAsset["status"], string>;

const BYTES_PER_MIB = 1024 * 1024;
const SECONDS_PER_MINUTE = 60;

export const formatMegabytes = (bytes: number): string =>
  `${Math.floor(bytes / BYTES_PER_MIB).toString()} MB`;

export const formatMinutes = (seconds: number): string => {
  const minutes = Math.floor(seconds / SECONDS_PER_MINUTE);
  if (minutes < 1) {
    return `${seconds.toString()} seconds`;
  }
  return `${minutes.toString()} ${minutes === 1 ? "minute" : "minutes"}`;
};

export const uploadFormSchema = (maxBytes: number) =>
  z.object({
    file: z
      .custom<File>((value) => value instanceof File, "Choose a video or audio file.")
      .superRefine((file, context) => {
        if (file.size === 0) {
          context.addIssue({ code: "custom", message: "This file is empty." });
          return;
        }
        if (file.size > maxBytes) {
          context.addIssue({
            code: "custom",
            message: `This file is ${formatMegabytes(file.size)}. The limit is ${formatMegabytes(maxBytes)}.`,
          });
        }
      }),
  });

export type UploadFormValues = z.input<ReturnType<typeof uploadFormSchema>>;
