import { expect, test } from "@playwright/test";

import { BillingSession } from "../../support/billing.js";
import { Creator, type Job, prepareBuiltinVoice } from "../../support/generation.js";
import { LISTEN_ACKNOWLEDGED, ListenStream } from "../../support/mcp.js";
import { createApiKey } from "../../support/mcp-oauth.js";

const MAX_LISTEN_STREAMS_PER_USER = 3;
const QUIET_WINDOW_MS = 5000;

let owner: Creator;
let ownerJob: Job;
let ownerKey: string;
let strangerKey: string;
const open: ListenStream[] = [];

test.describe.configure({ mode: "serial", timeout: 240000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(300000);
  const request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  owner = await Creator.funded(request);
  const stranger = await Creator.signup(request);
  ownerJob = await owner.awaitingApproval();
  ownerKey = (await createApiKey(owner.session, ["videos:read"])).key;
  strangerKey = (await createApiKey(stranger.session, ["videos:read"])).key;
});

test.afterEach(() => {
  for (const stream of open.splice(0)) stream.close();
});

async function listen(token: string, uris: readonly string[]): Promise<ListenStream> {
  const stream = await ListenStream.open(token, uris);
  open.push(stream);
  return stream;
}

function honoured(acknowledgement: { params?: Record<string, unknown> }): unknown {
  const notifications = acknowledgement.params?.["notifications"] as
    Record<string, unknown> | undefined;
  return notifications?.["resourceSubscriptions"] ?? null;
}

test("a user cannot hold more listen streams than the per-user cap", async ({ request }) => {
  const session = new BillingSession(request);
  await session.signup();
  const key = (await createApiKey(session, ["videos:read"])).key;

  for (let index = 0; index < MAX_LISTEN_STREAMS_PER_USER; index += 1) {
    const stream = await listen(key, []);
    expect((await stream.opened()).method).toBe(LISTEN_ACKNOWLEDGED);
  }
  const refused = await listen(key, []);
  const answer = await refused.opened();

  expect(answer.error?.code).toBe(-32600);
  expect(answer.error?.message).toMatch(/subscription streams/);
});

test("a stream never honours or delivers another user's video and its render", async () => {
  const uri = `motionile://videos/${ownerJob.id}`;
  const watcher = await listen(ownerKey, [uri]);
  const stranger = await listen(strangerKey, [uri]);

  expect(honoured(await watcher.opened())).toEqual([uri]);
  expect(honoured(await stranger.opened())).toBeNull();

  const approved = await owner.approve(ownerJob.id, 1);
  expect(approved.status(), await approved.text()).toBe(202);
  await watcher.first((message) => message.params?.["uri"] === uri, 120000);
  await new Promise((resolve) => setTimeout(resolve, QUIET_WINDOW_MS));

  expect(stranger.updates()).toEqual([]);
});
