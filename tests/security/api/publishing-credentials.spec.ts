import { randomBytes } from "node:crypto";

import { expect, test } from "@playwright/test";

import { signupWithRole } from "../../support/admin.js";
import type { BillingSession } from "../../support/billing.js";
import {
  fakeTokensFor,
  fragmentsIn,
  type Platform,
  type PublicationRecord,
  PUBLISH_TIMEOUT_MS,
  PublishingApi,
  type PublishingUser,
  publishingUser,
  stackLogs,
  targetFor,
} from "../../support/publishing.js";

const PLATFORMS: Platform[] = ["youtube", "x", "devto", "hashnode"];
const TOKEN_SHAPES = [/fake-access-[A-Za-z0-9_-]+/, /fake-refresh-[A-Za-z0-9_-]+/];

function secret(label: string): string {
  return `${label}-${randomBytes(9).toString("hex")}`;
}

test.describe.configure({ mode: "serial", timeout: 300000 });

test.describe("credentials never leave the server", () => {
  let owner: PublishingUser;
  let admin: BillingSession;
  let adminApi: PublishingApi;
  let publication: PublicationRecord;
  let eventText = "";
  const apiKey = secret("devto-key");
  const oauthCode = secret("youtube-code");
  const seededMarkers: string[] = [];
  const observed: { label: string; body: string }[] = [];

  function record(label: string, body: unknown): void {
    observed.push({ label, body: typeof body === "string" ? body : JSON.stringify(body) });
  }

  function markers(): string[] {
    return [apiKey, ...fakeTokensFor(apiKey), ...fakeTokensFor(oauthCode), ...seededMarkers];
  }

  test.beforeAll(async ({ playwright }) => {
    const request = await playwright.request.newContext();
    owner = await publishingUser(request, PLATFORMS);
    admin = await signupWithRole(request, "super_admin");
    adminApi = new PublishingApi(admin);
  });

  test("connecting with a key and with OAuth returns accounts without any credential", async () => {
    const keyed = await owner.api.connectWithKey("devto", apiKey);
    const keyedBody = await keyed.text();
    expect(keyed.status(), keyedBody).toBe(201);
    record("connect with key", keyedBody);

    const location = await owner.api.connectWithOAuth("youtube", oauthCode);
    expect(new URL(location).searchParams.get("result")).toBe("connected");
    record("oauth callback location", location);

    const seeded = await owner.api.seedAccount("x", { handle: "@leakcheck" });
    seededMarkers.push(...seeded.credentialMarkers);

    const accounts = await owner.api.accounts();
    expect(accounts.map((account) => account.platform).sort()).toEqual(["devto", "x", "youtube"]);
    record("accounts", accounts);
    for (const account of accounts) {
      expect(Object.keys(account)).not.toEqual(
        expect.arrayContaining(["accessToken", "refreshToken", "credentials", "apiKey", "secret"]),
      );
    }
  });

  test("validating an account and reading the lists show no credential", async () => {
    for (const account of await owner.api.accounts()) {
      const validated = await owner.creator.call(
        "POST",
        `/v1/publishing/accounts/${account.id}/validate`,
      );
      record(`validate ${account.platform}`, await validated.text());
    }
    record(
      "forms",
      await (await owner.creator.call("GET", "/v1/publishing/connection-forms")).text(),
    );
    record("platforms", await (await owner.creator.call("GET", "/v1/publishing/platforms")).text());
    const authorization = await owner.api.startOAuth("x");
    record("oauth start", await authorization.text());
  });

  test("rejected credentials are not echoed back in the error", async () => {
    const attempted = secret("rejected-key");
    const rejected = await owner.api.connectWithKey("hashnode", "invalid");
    const body = await rejected.text();
    expect(rejected.status(), body).toBe(422);
    record("rejected key", body);

    const oversized = await owner.creator.call("POST", "/v1/publishing/accounts", {
      platform: "devto",
      credentials: { api_key: attempted, surplus: attempted, other: attempted },
    });
    record("surplus fields", await oversized.text());
    expect(fragmentsIn(await oversized.text(), [attempted])).toEqual([]);

    const unknownField = await owner.creator.call("POST", "/v1/publishing/accounts", {
      platform: "devto",
      credentials: { "api key": attempted },
    });
    expect(unknownField.status()).toBe(422);
    expect(fragmentsIn(await unknownField.text(), [attempted])).toEqual([]);
  });

  test("a publication with a failing platform exposes no credential in any view", async () => {
    const accounts = await owner.api.accounts();
    const youtube = accounts.find((account) => account.platform === "youtube");
    const devto = accounts.find((account) => account.platform === "devto");
    const x = accounts.find((account) => account.platform === "x");
    if (youtube === undefined || devto === undefined || x === undefined) {
      throw new Error("The accounts were not connected");
    }
    await owner.api.queueFailures("x", { accountId: x.id, stage: "publish", kind: "auth" });
    const jobId = await owner.api.seedJob(["16:9"]);
    const draft = await owner.api.draft(jobId, [
      targetFor(youtube, { aspect: "16:9" }),
      targetFor(x, { aspect: "16:9" }),
      targetFor(devto, { aspect: "16:9" }),
    ]);
    record("draft", draft);
    record(
      "validate",
      await (await owner.api.caller.call("POST", `/v1/publications/${draft.id}/validate`)).text(),
    );
    record(
      "estimate",
      await (await owner.api.caller.call("GET", `/v1/publications/${draft.id}/estimate`)).text(),
    );

    const stream = await owner.api.openEvents(draft.id);
    const started = await owner.api.publishRequest(draft.id);
    record("publish", await started.text());
    publication = await owner.api.waitFor(draft.id, (item) =>
      ["completed", "partially_failed", "failed"].includes(item.status),
    );
    await stream.finished(PUBLISH_TIMEOUT_MS);
    eventText = stream.text;
    stream.close();

    record("publication", publication);
    record("events", eventText);
    const listed = await owner.api.caller.call("GET", "/v1/publications?limit=50");
    record("publication list", await listed.text());
    expect(publication.targets.find((target) => target.platform === "x")?.errorClass).toBe("auth");
  });

  test("an account the platform refused is marked expired and shows no credential", async () => {
    const accounts = await owner.api.accounts();
    const x = accounts.find((account) => account.platform === "x");
    expect(x?.status).toBe("expired");
    record("expired account", x);
  });

  test("the admin monitor, statistics, specs and audit never show a credential", async () => {
    const detail = await adminApi.caller.call(
      "GET",
      `/v1/admin/publishing/publications/${publication.id}`,
    );
    expect(detail.status(), await detail.text()).toBe(200);
    record("monitor detail", await detail.text());
    record(
      "monitor list",
      await (
        await adminApi.caller.call("GET", "/v1/admin/publishing/publications?limit=50")
      ).text(),
    );
    record(
      "statistics",
      await (await adminApi.caller.call("GET", "/v1/admin/publishing/statistics?days=7")).text(),
    );
    record("specs", await (await adminApi.caller.call("GET", "/v1/admin/publishing/specs")).text());

    for (const action of [
      "publishing.account_connected",
      "publication.created",
      "publication.published",
    ]) {
      const audit = await adminApi.caller.call(
        "GET",
        `/v1/admin/audit?limit=100&action=${action}&actorUserId=${owner.creator.userId}`,
      );
      expect(audit.status(), await audit.text()).toBe(200);
      record(`audit ${action}`, await audit.text());
    }
    const connected = await adminApi.caller.call(
      "GET",
      `/v1/admin/audit?limit=100&action=publishing.account_connected&actorUserId=${owner.creator.userId}`,
    );
    const entries = ((await connected.json()) as { items: { metadata: Record<string, unknown> }[] })
      .items;
    expect(entries.length).toBeGreaterThanOrEqual(2);
  });

  test("no response, event or audit entry contained a stored credential", () => {
    const leaks = observed.flatMap(({ label, body }) =>
      fragmentsIn(body, markers()).map((fragment) => `${label}: ${fragment.slice(0, 12)}`),
    );
    const shapes = observed.flatMap(({ label, body }) =>
      TOKEN_SHAPES.filter((shape) => shape.test(body)).map((shape) => `${label}: ${shape.source}`),
    );

    expect(observed.length).toBeGreaterThan(15);
    expect(leaks).toEqual([]);
    expect(shapes).toEqual([]);
  });

  test("the logs of the API and the worker never contained a stored credential", async () => {
    const logs = await stackLogs();

    expect(logs.length).toBeGreaterThan(0);
    expect(fragmentsIn(logs, markers())).toEqual([]);
    for (const shape of TOKEN_SHAPES) {
      expect(shape.test(logs), `logs matched ${shape.source}`).toBe(false);
    }
  });
});
