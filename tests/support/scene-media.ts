import { type APIResponse, expect } from "@playwright/test";

import type { UploadPart } from "./auth.js";
import { sendForm } from "./forms.js";
import type { StoryboardContent, StoryboardScene, StoryboardView } from "./generation.js";
import type { Caller } from "./workspace-api.js";

export const SCENE_UPLOADS_PATH = "/v1/media/scene-uploads";
export const STOCK_SEARCH_PATH = "/v1/media/stock/search";
export const STOCK_RESOLVE_PATH = "/v1/media/stock/resolve";
export const MEDIA_WAIT_MS = 240000;
export const PIXABAY_ATTRIBUTION = "Images and videos from Pixabay";
export const PEXELS_ATTRIBUTION = "Photos provided by Pexels";
export const PIXABAY_URL = "https://pixabay.com/";
export const PEXELS_URL = "https://www.pexels.com";
export const CALM_SCENE = "a calm forest lake at sunrise with mist over the water";

export type MediaRole = "background" | "illustration" | "photo" | "b-roll" | "icon";
export type SelectionKind = "auto" | "stock" | "upload" | "none" | "regenerate";

export interface MediaSelection {
  kind: SelectionKind;
  provider?: "pixabay" | "pexels";
  stockId?: string;
  assetId?: string;
  descriptionOverride?: string;
}

export interface MediaRequest {
  id: string;
  role: MediaRole;
  description: string;
  mood?: string;
  aspects: string[];
  altText: string;
  selection: MediaSelection;
}

export interface Claim {
  id: string;
  text: string;
  source: "user_input" | "knowledge_chunk" | "web_source";
  sourceRef?: string | null;
  sceneIds: string[];
}

export interface SceneV3 extends StoryboardScene {
  mediaRequests?: MediaRequest[];
}

export interface StoryboardV3Content extends StoryboardContent {
  version: 3;
  videoType: string;
  aspects: string[];
  claims?: Claim[];
  scenes: SceneV3[];
}

export interface SceneUploadView {
  assetId: string;
  kind: string;
  width: number;
  height: number;
  variants: Record<string, string>;
  previewUrl: string;
}

export interface AttributionLink {
  provider: string;
  text: string;
  url: string;
}

export interface StockItem {
  provider: "pixabay" | "pexels";
  stockId: string;
  kind: string;
  previewUrl: string;
  pageUrl: string;
  authorName: string;
  authorUrl: string;
  licenseName: string;
  licenseUrl: string;
  attribution: string;
}

export interface StockSearchResult {
  items: StockItem[];
  attributionLinks: AttributionLink[];
}

export interface SceneMediaItem {
  id: string;
  sceneId: string;
  position: number;
  requestId: string;
  role: MediaRole;
  status: "pending" | "ready" | "fallback" | "removed";
  source: "generated" | "stock" | "user_upload" | null;
  kind: string | null;
  assetId: string | null;
  previewUrl: string | null;
  failureCode: string | null;
  aiGenerated: boolean;
  credit: { source: string; attribution: string | null; provider: string | null } | null;
}

export interface JobMediaView {
  items: SceneMediaItem[];
  credits: string[];
  attributionLinks: AttributionLink[];
}

export function storyboardV3(view: StoryboardView): StoryboardV3Content {
  expect(
    view.content["version"],
    "Phase 13 jobs plan storyboard@3 once the format skills are seeded",
  ).toBe(3);
  return structuredClone(view.content) as StoryboardV3Content;
}

export function mediaRequest(
  id: string,
  description: string,
  aspects: readonly string[],
  overrides: Partial<MediaRequest> = {},
): MediaRequest {
  return {
    id,
    role: "photo",
    description,
    aspects: [...aspects],
    altText: description,
    selection: { kind: "auto" },
    ...overrides,
  };
}

export function withMediaRequest(
  content: StoryboardV3Content,
  request: MediaRequest,
  sceneIndex = 0,
): StoryboardV3Content {
  const edited = structuredClone(content);
  const scene = edited.scenes[sceneIndex];
  if (scene === undefined) throw new Error(`The storyboard has no scene ${String(sceneIndex + 1)}`);
  scene.mediaRequests = [...(scene.mediaRequests ?? []), request];
  return edited;
}

export function withClaim(content: StoryboardV3Content, claim: Claim): StoryboardV3Content {
  const edited = structuredClone(content);
  edited.claims = [...(edited.claims ?? []), claim];
  return edited;
}

export async function uploadSceneImage(
  caller: Caller,
  file: UploadPart,
  rightsAttested: string | null = "true",
): Promise<APIResponse> {
  return sendForm(caller, "PUT", SCENE_UPLOADS_PATH, {
    file,
    ...(rightsAttested === null ? {} : { rightsAttested }),
  });
}

export async function sceneUpload(caller: Caller, file: UploadPart): Promise<SceneUploadView> {
  const response = await uploadSceneImage(caller, file);
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()) as SceneUploadView;
}

export async function searchStock(
  caller: Caller,
  query: string,
  kind = "photo",
): Promise<APIResponse> {
  const parameters = new URLSearchParams({ q: query, kind });
  return caller.call("GET", `${STOCK_SEARCH_PATH}?${parameters.toString()}`);
}

export async function stockResults(caller: Caller, query: string): Promise<StockSearchResult> {
  const response = await searchStock(caller, query);
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()) as StockSearchResult;
}

export async function jobMediaResponse(caller: Caller, jobId: string): Promise<APIResponse> {
  return caller.call("GET", `/v1/jobs/${jobId}/media`);
}

export async function jobMedia(caller: Caller, jobId: string): Promise<JobMediaView> {
  const response = await jobMediaResponse(caller, jobId);
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()) as JobMediaView;
}

export async function waitForMediaItem(
  caller: Caller,
  jobId: string,
  requestId: string,
  statuses: readonly SceneMediaItem["status"][],
  timeout = MEDIA_WAIT_MS,
): Promise<SceneMediaItem> {
  let latest: SceneMediaItem | undefined;
  await expect
    .poll(
      async () => {
        latest = (await jobMedia(caller, jobId)).items.find((item) => item.requestId === requestId);
        return latest !== undefined && statuses.includes(latest.status);
      },
      { timeout, intervals: [1000, 2000, 5000] },
    )
    .toBe(true);
  if (latest === undefined) throw new Error(`The media request ${requestId} was never resolved`);
  return latest;
}
