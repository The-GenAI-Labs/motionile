import {
  zMediaSelectionKind,
  zStockProviderName,
  zStoryboard,
  zStoryboardV3,
} from "@motionile/api-contract";
import { z } from "zod";

import type {
  AnyStoryboard,
  Aspect,
  Claim,
  MediaRequest,
  MediaSelection,
  StoryboardLimits,
} from "@/features/generation/types/generation.types";

export const MAX_ON_SCREEN_LINES = 6;
export const MAX_ON_SCREEN_LINE_CHARS = 120;
export const NEW_SCENE_SECONDS = 5;
export const DEFAULT_LAYOUT_NOTE = "Follow the visual brief for this aspect ratio.";
export const SCENE_ID_PATTERN = /^s(\d+)$/;

export const parseLines = (text: string): string[] =>
  text
    .split(/\r\n|\n|\r/)
    .map((line) => line.trim())
    .filter((line) => line !== "");

export const mediaSelectionDraftSchema = z
  .object({
    requestId: z.string(),
    kind: zMediaSelectionKind,
    provider: zStockProviderName.nullable(),
    stockId: z.string().nullable(),
    assetId: z.string().nullable(),
  })
  .superRefine((selection, context) => {
    if (selection.kind === "stock" && (selection.provider === null || selection.stockId === null)) {
      context.addIssue({ code: "custom", message: "Pick a stock photo or clip for this image." });
    }
    if (selection.kind === "upload" && selection.assetId === null) {
      context.addIssue({ code: "custom", message: "Upload an image for this request." });
    }
  });

export type MediaSelectionDraft = z.output<typeof mediaSelectionDraftSchema>;

export const sceneDraftSchema = z.object({
  sceneId: z.string(),
  goal: z
    .string()
    .trim()
    .min(1, "Describe the goal of this scene.")
    .max(300, "Keep the goal under 300 characters."),
  narration: z
    .string()
    .trim()
    .min(1, "Write the narration for this scene.")
    .max(2000, "Keep the narration under 2,000 characters."),
  visualBrief: z
    .string()
    .trim()
    .min(1, "Describe what the scene should show.")
    .max(4000, "Keep the visual brief under 4,000 characters."),
  onScreenText: z.string().superRefine((text, context) => {
    const lines = parseLines(text);
    if (lines.length > MAX_ON_SCREEN_LINES) {
      context.addIssue({ code: "custom", message: "Use at most 6 lines of on-screen text." });
    }
    if (lines.some((line) => line.length > MAX_ON_SCREEN_LINE_CHARS)) {
      context.addIssue({
        code: "custom",
        message: "Keep each line of on-screen text under 120 characters.",
      });
    }
  }),
  durationSeconds: z
    .number({ error: "Enter a duration in seconds." })
    .min(1, "Use at least 1 second.")
    .max(120, "Use at most 120 seconds."),
  media: z.array(mediaSelectionDraftSchema),
});

export const storyboardDraftSchema = z.object({
  title: z
    .string()
    .trim()
    .min(1, "Give the video a title.")
    .max(120, "Keep the title under 120 characters."),
  summary: z
    .string()
    .trim()
    .min(1, "Summarise the video.")
    .max(600, "Keep the summary under 600 characters."),
  scenes: z
    .array(sceneDraftSchema)
    .min(2, "A storyboard needs at least 2 scenes.")
    .max(12, "A storyboard can have at most 12 scenes."),
});

export type SceneDraft = z.output<typeof sceneDraftSchema>;
export type StoryboardDraft = z.output<typeof storyboardDraftSchema>;

export const selectionDraftOf = (request: MediaRequest): MediaSelectionDraft => ({
  requestId: request.id,
  kind: request.selection?.kind ?? "auto",
  provider: request.selection?.provider ?? null,
  stockId: request.selection?.stockId ?? null,
  assetId: request.selection?.assetId ?? null,
});

export const mediaRequestsOf = (
  storyboard: AnyStoryboard,
  sceneId: string,
): readonly MediaRequest[] => {
  if (storyboard.version !== 3) {
    return [];
  }
  return storyboard.scenes.find((scene) => scene.id === sceneId)?.mediaRequests ?? [];
};

export const toDraft = (storyboard: AnyStoryboard): StoryboardDraft => ({
  title: storyboard.title,
  summary: storyboard.summary,
  scenes: storyboard.scenes.map((scene) => ({
    sceneId: scene.id,
    goal: scene.goal,
    narration: scene.narration,
    visualBrief: scene.visualBrief,
    onScreenText: (scene.onScreenText ?? []).join("\n"),
    durationSeconds: scene.targetDurationMs / 1000,
    media: mediaRequestsOf(storyboard, scene.id).map(selectionDraftOf),
  })),
});

const defaultLayoutNotes = (aspects: readonly Aspect[]): Record<string, string> =>
  Object.fromEntries(aspects.map((aspect) => [aspect, DEFAULT_LAYOUT_NOTE]));

export const selectionFromDraft = (
  draft: MediaSelectionDraft,
  previous: MediaSelection | undefined,
): MediaSelection => {
  const override =
    previous?.descriptionOverride === undefined || previous.descriptionOverride === null
      ? {}
      : { descriptionOverride: previous.descriptionOverride };
  if (draft.kind === "stock") {
    return { kind: "stock", provider: draft.provider, stockId: draft.stockId, ...override };
  }
  if (draft.kind === "upload") {
    return { kind: "upload", assetId: draft.assetId, ...override };
  }
  return { kind: draft.kind, ...override };
};

const sameSelection = (draft: MediaSelectionDraft, request: MediaRequest): boolean => {
  const current = selectionDraftOf(request);
  return (
    current.kind === draft.kind &&
    current.provider === draft.provider &&
    current.stockId === draft.stockId &&
    current.assetId === draft.assetId
  );
};

export const mergeMediaRequests = (
  requests: readonly MediaRequest[],
  drafts: readonly MediaSelectionDraft[],
): MediaRequest[] =>
  requests.map((request) => {
    const draft = drafts.find((candidate) => candidate.requestId === request.id);
    if (draft === undefined || sameSelection(draft, request)) {
      return request;
    }
    return { ...request, selection: selectionFromDraft(draft, request.selection) };
  });

export const keepClaims = (claims: readonly Claim[], sceneIds: ReadonlySet<string>): Claim[] =>
  claims
    .map((claim) => ({ ...claim, sceneIds: claim.sceneIds.filter((id) => sceneIds.has(id)) }))
    .filter((claim) => claim.sceneIds.length > 0);

export const toStoryboard = (base: AnyStoryboard, draft: StoryboardDraft): AnyStoryboard => {
  const scenes = draft.scenes.map((scene, position) => {
    const original = base.scenes.find((candidate) => candidate.id === scene.sceneId);
    return {
      id: scene.sceneId,
      position,
      goal: scene.goal,
      narration: scene.narration,
      visualBrief: scene.visualBrief,
      onScreenText: parseLines(scene.onScreenText),
      targetDurationMs: Math.round(scene.durationSeconds * 1000),
      layoutNotes: original?.layoutNotes ?? defaultLayoutNotes(base.aspects),
      keyTerms: original?.keyTerms ?? [],
      visualSkills: original?.visualSkills ?? [],
      ...(original?.citations === undefined ? {} : { citations: original.citations }),
    };
  });
  if (base.version !== 3) {
    return zStoryboard.parse({ ...base, title: draft.title, summary: draft.summary, scenes });
  }
  const ids = new Set(scenes.map((scene) => scene.id));
  return zStoryboardV3.parse({
    ...base,
    title: draft.title,
    summary: draft.summary,
    scenes: scenes.map((scene) => {
      const requests = mediaRequestsOf(base, scene.id);
      const drafted = draft.scenes.find((candidate) => candidate.sceneId === scene.id);
      return requests.length === 0
        ? scene
        : { ...scene, mediaRequests: mergeMediaRequests(requests, drafted?.media ?? []) };
    }),
    claims: keepClaims(base.claims ?? [], ids),
  });
};

export const nextSceneId = (existing: readonly string[]): string => {
  const highest = existing.reduce((max, id) => {
    const match = SCENE_ID_PATTERN.exec(id);
    return match?.[1] === undefined ? max : Math.max(max, Number(match[1]));
  }, 0);
  return `s${String(highest + 1)}`;
};

export const newSceneDraft = (existing: readonly string[]): SceneDraft => ({
  sceneId: nextSceneId(existing),
  goal: "",
  narration: "",
  visualBrief: "",
  onScreenText: "",
  durationSeconds: NEW_SCENE_SECONDS,
  media: [],
});

export const wordCount = (text: string): number => {
  const trimmed = text.trim();
  return trimmed === "" ? 0 : trimmed.split(/\s+/).length;
};

export const spokenSeconds = (narration: string, limits: StoryboardLimits): number =>
  wordCount(narration) / limits.nominalWordsPerSecond;

export type RateVerdict = "ok" | "too_fast" | "too_slow";

export const rateVerdict = (
  narration: string,
  durationSeconds: number,
  limits: StoryboardLimits,
): RateVerdict => {
  const words = wordCount(narration);
  if (words === 0 || durationSeconds <= 0) {
    return "ok";
  }
  const rate = words / durationSeconds;
  if (rate > limits.maxWordsPerSecond) {
    return "too_fast";
  }
  return rate < limits.minWordsPerSecond ? "too_slow" : "ok";
};

export type TotalVerdict = "ok" | "too_long" | "too_short";

export const totalVerdict = (
  totalSeconds: number,
  requestedSeconds: number,
  tolerancePercent: number,
): TotalVerdict => {
  const tolerance = (requestedSeconds * tolerancePercent) / 100;
  if (totalSeconds > requestedSeconds + tolerance) {
    return "too_long";
  }
  return totalSeconds < requestedSeconds - tolerance ? "too_short" : "ok";
};

export const onScreenCharacterLimit = (
  limits: StoryboardLimits,
  aspects: readonly Aspect[],
): number | null => {
  const applicable = limits.onScreenText
    .filter((entry) => aspects.includes(entry.aspect))
    .map((entry) => entry.characters);
  return applicable.length === 0 ? null : Math.min(...applicable);
};

export const onScreenCharacters = (text: string): number =>
  parseLines(text).reduce((sum, line) => sum + line.length, 0);

export const totalSeconds = (scenes: readonly Pick<SceneDraft, "durationSeconds">[]): number =>
  scenes.reduce(
    (sum, scene) => sum + (Number.isFinite(scene.durationSeconds) ? scene.durationSeconds : 0),
    0,
  );

export const sceneIndexFromField = (field: string): number | null => {
  const match = /(?:^|\.)scenes\.(\d+)(?:\.|$)/.exec(field);
  return match?.[1] === undefined ? null : Number(match[1]);
};
