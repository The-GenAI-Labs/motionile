import { expect, test } from "@playwright/test";

import { expectProblem } from "../../support/billing.js";
import { Creator, type Job, prepareBuiltinVoice } from "../../support/generation.js";
import {
  canary,
  containsAny,
  contextReadyEvent,
  createMemory,
  type JobDetail,
  MARKDOWN_TYPE,
  type MemoryRecord,
  notesText,
  readDetail,
  readySource,
  skillName,
  type SkillRecord,
  type SourceRecord,
  startWorkspaceJob,
  textPart,
  uploadSource,
  waitForScan,
  waitForSource,
  workspaceJobBody,
} from "../../support/workspace-api.js";

const QUESTION = "How does a hash map handle collisions?";
const APPROVAL_WAIT_MS = 120000;

interface Material {
  user: Creator;
  memoryText: string;
  memory: MemoryRecord;
  sourceText: string;
  sourceTitle: string;
  source: SourceRecord;
  skillBody: string;
  skill: SkillRecord;
  job: Job;
  detail: JobDetail;
  contextIds: {
    memoryIds: string[];
    sourceIds: string[];
    chunkIds: string[];
    userSkills: string[];
  };
}

function skillDraft(name: string, bodyCanary: string): Record<string, unknown> {
  return {
    name,
    description: "Keeps scenes calm and readable for every explainer.",
    layer: "visual",
    body: `# Calm scenes\n\nUse one idea per scene and keep the ${bodyCanary} cue subtle.\n`,
  };
}

async function materialFor(user: Creator, label: string): Promise<Material> {
  const memoryText = `Greet the audience with the ${canary(`${label}mem`)} phrase`;
  const sourceMarker = canary(`${label}src`);
  const sourceTitle = `Notes ${canary(`${label}title`)}`;
  const skillCanary = canary(`${label}skl`);
  const name = skillName(`${label}-skill`);
  const memory = await createMemory(user, memoryText);
  const source = await readySource(user, notesText("Hash map notes", sourceMarker), sourceTitle);
  const created = await user.call("POST", "/v1/skills", skillDraft(name, skillCanary));
  expect(created.status(), await created.text()).toBe(201);
  const skill = await waitForScan(user, ((await created.json()) as SkillRecord).id, "passed");
  const started = await startWorkspaceJob(user, QUESTION, {
    sourceIds: [source.id],
    pinnedSkillIds: [skill.id],
  });
  const job = await user.waitForJob(started.id, ["awaiting_approval"]);
  const ready = await contextReadyEvent(user, job.id);
  const payload = ready.payload;
  return {
    user,
    memoryText,
    memory,
    sourceText: sourceMarker,
    sourceTitle,
    source,
    skillBody: skillCanary,
    skill,
    job,
    detail: await readDetail(user, job.id),
    contextIds: {
      memoryIds: (payload["memoryIds"] ?? []) as string[],
      sourceIds: (payload["sourceIds"] ?? []) as string[],
      chunkIds: (payload["chunkIds"] ?? []) as string[],
      userSkills: (payload["userSkills"] ?? []) as string[],
    },
  };
}

function secretsOf(material: Material): string[] {
  return [
    material.memoryText,
    material.memory.id,
    material.sourceText,
    material.sourceTitle,
    material.source.id,
    material.skillBody,
    material.skill.id,
    material.skill.slug,
    ...material.contextIds.chunkIds,
  ];
}

async function everythingVisibleAbout(user: Creator, job: Job): Promise<string> {
  const stream = await user.openEvents(job.id);
  try {
    await expect
      .poll(() => stream.events.some((event) => event.type === "approval.requested"), {
        timeout: APPROVAL_WAIT_MS,
        intervals: [250, 500, 1000],
      })
      .toBe(true);
    const streamText = stream.text;
    const detail = await user.call("GET", `/v1/jobs/${job.id}`);
    const storyboard = await user.call("GET", `/v1/jobs/${job.id}/storyboard`);
    const jobs = await user.call("GET", "/v1/jobs?limit=100");
    const sources = await user.call("GET", "/v1/knowledge/sources?limit=100");
    const memories = await user.call("GET", "/v1/memory?limit=100");
    const skills = await user.call("GET", "/v1/skills?limit=100");
    const parts = [
      streamText,
      ...(await Promise.all(
        [detail, storyboard, jobs, sources, memories, skills].map((r) => r.text()),
      )),
    ];
    return parts.join("\n");
  } finally {
    stream.close();
  }
}

let first: Material;
let second: Material;
let bare: Job;

test.describe.configure({ mode: "serial", timeout: 300000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(900000);
  const request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  first = await materialFor(await Creator.funded(request), "alpha");
  second = await materialFor(await Creator.funded(request), "bravo");
  const started = await startWorkspaceJob(second.user, QUESTION, {}, { reviewStoryboard: true });
  bare = await second.user.waitForJob(started.id, ["awaiting_approval"]);
});

test("the first user's job used the memory, the source and the skill it was given", () => {
  expect(first.detail.usedMemories.map((memory) => memory.id)).toContain(first.memory.id);
  expect(first.detail.usedSources.map((used) => used.sourceId)).toContain(first.source.id);
  expect(first.detail.usedSkills.filter((used) => used.isUser).map((used) => used.slug)).toEqual([
    first.skill.slug,
  ]);
  expect(first.contextIds.memoryIds).toContain(first.memory.id);
  expect(first.contextIds.sourceIds).toContain(first.source.id);
  expect(first.contextIds.chunkIds.length).toBeGreaterThan(0);
  expect(first.contextIds.userSkills).toContain(first.skill.slug);
});

test("the second user's job used only the second user's own material", () => {
  expect(second.detail.usedMemories.map((memory) => memory.id)).toEqual([second.memory.id]);
  expect(second.detail.usedSources.map((used) => used.sourceId)).toEqual([second.source.id]);
  expect(second.detail.usedSkills.filter((used) => used.isUser).map((used) => used.slug)).toEqual([
    second.skill.slug,
  ]);
  expect(second.contextIds.memoryIds).toEqual([second.memory.id]);
  expect(second.contextIds.sourceIds).toEqual([second.source.id]);
  for (const chunkId of second.contextIds.chunkIds) {
    expect(first.contextIds.chunkIds).not.toContain(chunkId);
  }
});

test("nothing visible to the second user contains anything of the first user", async () => {
  const visible = await everythingVisibleAbout(second.user, second.job);

  expect(containsAny(visible, secretsOf(first))).toEqual([]);
});

test("nothing visible to the first user contains anything of the second user", async () => {
  const visible = await everythingVisibleAbout(first.user, first.job);

  expect(containsAny(visible, secretsOf(second))).toEqual([]);
});

test("a job of the second user without any material uses no memory of the first and no user skill", async () => {
  const detail = await readDetail(second.user, bare.id);
  const ready = await contextReadyEvent(second.user, bare.id);

  expect(detail.usedSources).toEqual([]);
  expect(detail.citations.flatMap((scene) => scene.citations)).toEqual([]);
  expect(detail.usedMemories.map((memory) => memory.id)).not.toContain(first.memory.id);
  expect(detail.usedSkills.filter((used) => used.isUser).map((used) => used.slug)).not.toContain(
    first.skill.slug,
  );
  expect(containsAny(JSON.stringify(detail), secretsOf(first))).toEqual([]);
  expect(containsAny(JSON.stringify(ready.payload), secretsOf(first))).toEqual([]);
});

test("the second user cannot attach the source of the first user to a job", async () => {
  const response = await second.user.createJob(
    workspaceJobBody(QUESTION, { sourceIds: [first.source.id] }),
  );

  await expectProblem(response, 404, "knowledge_source_not_found");
  expect(
    containsAny(
      await response.text(),
      secretsOf(first).filter((secret) => secret !== first.source.id),
    ),
  ).toEqual([]);
});

test("the second user cannot pin the skill of the first user", async () => {
  const response = await second.user.createJob(
    workspaceJobBody(QUESTION, { pinnedSkillIds: [first.skill.id] }),
  );

  await expectProblem(response, 422, "pinned_skills_unfit");
  expect(containsAny(await response.text(), [first.skillBody, first.skill.slug])).toEqual([]);
});

test("the same memory text is accepted for another user and does not reveal that it already exists", async () => {
  const copy = await second.user.call("POST", "/v1/memory", {
    kind: "preference",
    content: first.memoryText,
  });

  expect(copy.status(), await copy.text()).toBe(201);
  const created = (await copy.json()) as MemoryRecord;
  expect(created.id).not.toBe(first.memory.id);
  const owners = (await (await first.user.call("GET", "/v1/memory?limit=100")).json()) as {
    items: MemoryRecord[];
  };
  expect(owners.items.map((item) => item.id)).toEqual([first.memory.id]);
});

test("the same document is accepted for another user and becomes that user's own ready source", async () => {
  const response = await uploadSource(
    second.user,
    textPart("My own copy.md", notesText("Hash map notes", first.sourceText), MARKDOWN_TYPE),
  );

  expect(response.status(), await response.text()).toBe(201);
  const created = (await response.json()) as SourceRecord;
  const finished = await waitForSource(second.user, created.id);
  expect(finished.id).not.toBe(first.source.id);
  expect(finished.status, JSON.stringify(finished)).toBe("ready");
  expect(finished.errorCode).toBeNull();
});

test("the same skill name is accepted for another user and does not reveal that it already exists", async () => {
  const response = await second.user.call(
    "POST",
    "/v1/skills",
    skillDraft(first.skill.slug, canary("bravoname")),
  );

  expect(response.status(), await response.text()).toBe(201);
  expect(((await response.json()) as SkillRecord).id).not.toBe(first.skill.id);
});
