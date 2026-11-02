import { expect, type Page } from "@playwright/test";

import type { Creator } from "./generation.js";
import {
  chooseLandscapeOnly,
  E2E_DURATION_SECONDS,
  setLengthSeconds,
  setStoryboardReview,
} from "./generation-ui.js";
import { INGESTION_TIMEOUT_MS, KNOWLEDGE_FIXTURE_PAGE } from "./knowledge.js";

export const MEMORY_TEXT = "Prefers analogies drawn from gardening";
export const PROPOSED_MEMORY_TEXT = "Prefers short explanations with one concrete example.";
export const CONTEXT_QUERY = "How does DNS resolve a domain name?";

export interface SourceRecord {
  id: string;
  status: string;
  title: string | null;
}

export interface JobDetailRecord {
  id: string;
  status: string;
  options: { sourceIds: string[]; webSearch: string | null; pinnedSkillIds: string[] };
  usedMemories: { id: string; content: string }[];
  usedSources: { title: string; kind: string; sourceId: string | null }[];
  usedSkills: { name: string; slug: string; version: number; isUser: boolean; selection: string }[];
  citations: { sceneId: string; citations: { sourceTitle: string; excerpt: string }[] }[];
  webSearch: { mode: string | null; searched: boolean; pages: number };
  feedback: { rating: number; tags: string[]; comment: string | null } | null;
}

export async function seedMemory(creator: Creator, content: string): Promise<string> {
  const created = await creator.session.json<{ id: string; status: string }>(
    await creator.call("POST", "/v1/memory", { content, kind: "preference" }),
    201,
  );
  expect(created.status).toBe("active");
  return created.id;
}

export async function addReadySource(
  creator: Creator,
  url: string = KNOWLEDGE_FIXTURE_PAGE,
): Promise<SourceRecord> {
  const created = await creator.session.json<SourceRecord>(
    await creator.call("POST", "/v1/knowledge/sources/urls", { url }),
    201,
  );
  let latest = created;
  await expect
    .poll(
      async () => {
        latest = await creator.session.json<SourceRecord>(
          await creator.call("GET", `/v1/knowledge/sources/${created.id}`),
          200,
        );
        return latest.status;
      },
      { timeout: INGESTION_TIMEOUT_MS, intervals: [500, 1000, 2000] },
    )
    .toBe("ready");
  return latest;
}

export async function jobDetail(creator: Creator, jobId: string): Promise<JobDetailRecord> {
  return creator.session.json<JobDetailRecord>(await creator.call("GET", `/v1/jobs/${jobId}`), 200);
}

export async function openShortCreateForm(
  page: Page,
  query: string = CONTEXT_QUERY,
): Promise<void> {
  await page.goto("/create");
  await expect(page.getByRole("heading", { name: "Create a video" })).toBeVisible();
  await page.getByRole("textbox", { name: "What should the video explain?" }).fill(query);
  await setLengthSeconds(page, E2E_DURATION_SECONDS);
  await chooseLandscapeOnly(page);
  await setStoryboardReview(page, false);
}
