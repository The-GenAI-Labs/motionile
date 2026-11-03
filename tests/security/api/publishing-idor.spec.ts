import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { signupWithRole } from "../../support/admin.js";
import { AuthApi } from "../../support/auth.js";
import { expectProblem } from "../../support/billing.js";
import { userWithPermissions } from "../../support/generation.js";
import {
  type PublicationRecord,
  PUBLISH_TIMEOUT_MS,
  type PublishingUser,
  publishingUser,
  type SeededAccount,
  targetFor,
} from "../../support/publishing.js";

const ADMIN_ROUTES: [string, string, Record<string, unknown> | undefined][] = [
  ["GET", "/v1/admin/publishing/specs", undefined],
  ["PATCH", "/v1/admin/publishing/specs/devto", { version: 1, isEnabled: true }],
  ["GET", "/v1/admin/publishing/publications", undefined],
  ["GET", `/v1/admin/publishing/publications/${randomUUID()}`, undefined],
  ["POST", `/v1/admin/publishing/targets/${randomUUID()}/reprocess`, undefined],
  ["GET", "/v1/admin/publishing/statistics", undefined],
];

function firstOf<Item>(items: readonly Item[]): Item {
  const item = items[0];
  if (item === undefined) throw new Error("The list is empty");
  return item;
}

function secondOf<Item>(items: readonly Item[]): Item {
  const item = items[1];
  if (item === undefined) throw new Error("The list has no second item");
  return item;
}

test.describe.configure({ mode: "serial", timeout: 300000 });

test.describe("one user cannot reach another user's publishing data", () => {
  let owner: PublishingUser;
  let intruder: PublishingUser;
  let ownerAccounts: SeededAccount[];
  let publication: PublicationRecord;
  let draft: PublicationRecord;
  let jobId: string;

  test.beforeAll(async ({ playwright }) => {
    const request = await playwright.request.newContext();
    owner = await publishingUser(request, ["youtube", "devto", "x"]);
    intruder = await publishingUser(await playwright.request.newContext(), [
      "youtube",
      "devto",
      "x",
    ]);
    ownerAccounts = [
      await owner.api.seedAccount("youtube", { handle: "@owner" }),
      await owner.api.seedAccount("x", { handle: "@owner_x" }),
    ];
    jobId = await owner.api.seedJob(["16:9"]);
    const targets = ownerAccounts.map((account) => targetFor(account, { aspect: "16:9" }));
    publication = await owner.api.draft(jobId, targets);
    await owner.api.publish(publication.id);
    publication = await owner.api.waitForStatus(publication.id, [
      "completed",
      "partially_failed",
      "failed",
    ]);
    draft = await owner.api.draft(jobId, [targetFor(firstOf(ownerAccounts), { aspect: "16:9" })]);
  });

  test("the intruder's account list never contains the owner's accounts", async () => {
    const listed = await intruder.api.accounts(true);

    expect(listed.map((account) => account.id)).not.toEqual(
      expect.arrayContaining(ownerAccounts.map((account) => account.id)),
    );
    expect(listed).toEqual([]);
  });

  test("validating, disconnecting or inspecting another user's account is not found", async () => {
    const account = firstOf(ownerAccounts);

    const validate = await intruder.creator.call(
      "POST",
      `/v1/publishing/accounts/${account.id}/validate`,
    );
    const disconnect = await intruder.creator.call(
      "DELETE",
      `/v1/publishing/accounts/${account.id}`,
    );
    const stored = await intruder.creator.call(
      "GET",
      `/v1/_test/publishing/accounts/${account.id}/credentials`,
    );

    await expectProblem(validate, 404, "account_not_found");
    await expectProblem(disconnect, 404, "account_not_found");
    await expectProblem(stored, 404, "account_not_found");
    const still = (await owner.api.accounts()).find((item) => item.id === account.id);
    expect(still?.status).toBe("active");
    expect(await owner.api.credentialsStored(account.id)).toBe(true);
  });

  test("another user's publication cannot be read, edited, validated, estimated, published or cancelled", async () => {
    const id = draft.id;
    const target = firstOf(draft.targets);
    const attempts = [
      await intruder.creator.call("GET", `/v1/publications/${id}`),
      await intruder.creator.call("PATCH", `/v1/publications/${id}`, { masterCaption: "hijacked" }),
      await intruder.creator.call("POST", `/v1/publications/${id}/validate`),
      await intruder.creator.call("GET", `/v1/publications/${id}/estimate`),
      await intruder.api.publishRequest(id),
      await intruder.api.cancel(id),
      await intruder.api.retry(id, target.id),
      await intruder.api.resolve(id, target.id, { outcome: "retry" }),
    ];

    for (const response of attempts) {
      expect(response.status(), await response.text()).toBe(404);
      expect(((await response.json()) as { code: string }).code).toMatch(
        /^publication(_target)?_not_found$/,
      );
    }
    const unchanged = await owner.api.get(id);
    expect(unchanged.status).toBe("draft");
    expect(unchanged.masterCaption).toBeNull();
  });

  test("another user's targets cannot be retried or resolved through the owner's publication", async () => {
    const target = firstOf(publication.targets);

    const retried = await intruder.api.retry(publication.id, target.id);
    const resolved = await intruder.api.resolve(publication.id, target.id, {
      outcome: "published",
      url: "https://example.com/stolen",
    });

    expect(retried.status()).toBe(404);
    expect(resolved.status()).toBe(404);
    const after = await owner.api.get(publication.id);
    expect(after.targets.find((item) => item.id === target.id)?.status).toBe(target.status);
  });

  test("the event stream of another user's publication answers not found without data", async () => {
    const stream = await intruder.api.openEvents(publication.id);
    await stream.finished(PUBLISH_TIMEOUT_MS);

    expect(stream.status).toBe(404);
    expect(stream.text).not.toContain(firstOf(ownerAccounts).id);
    expect(stream.text).not.toContain("snapshot");
    stream.close();
  });

  test("the intruder's publication list is empty and filters cannot widen it", async () => {
    const listed = await intruder.creator.call("GET", "/v1/publications?limit=100");
    const byJob = await intruder.creator.call("GET", `/v1/publications?jobId=${jobId}`);

    expect(((await listed.json()) as { items: unknown[] }).items).toEqual([]);
    expect(((await byJob.json()) as { items: unknown[] }).items).toEqual([]);
  });

  test("a publication cannot be created from another user's job or for another user's account", async () => {
    const intruderAccount = await intruder.api.seedAccount("youtube", { handle: "@intruder" });
    const intruderJob = await intruder.api.seedJob(["16:9"]);

    const foreignJob = await intruder.api.createPublication(jobId, [targetFor(intruderAccount)]);
    const foreignAccount = await intruder.api.createPublication(intruderJob, [
      targetFor(firstOf(ownerAccounts)),
    ]);
    const mixed = await intruder.api.createPublication(intruderJob, [
      targetFor(intruderAccount),
      targetFor(secondOf(ownerAccounts)),
    ]);

    expect(foreignJob.status()).toBe(404);
    expect([404, 422]).toContain(foreignAccount.status());
    expect([404, 422]).toContain(mixed.status());
    const listed = await intruder.creator.call("GET", "/v1/publications?limit=100");
    expect(((await listed.json()) as { items: unknown[] }).items).toEqual([]);
  });

  test("another user's rendition files are not reachable through the job or render routes", async () => {
    const job = await intruder.creator.call("GET", `/v1/jobs/${jobId}`);
    const library = await intruder.creator.library();

    expect(job.status()).toBe(404);
    expect(library.items.map((item) => item.jobId)).not.toContain(jobId);
  });

  test("unauthenticated callers get 401 from every publishing route", async ({ playwright }) => {
    const anonymous = new AuthApi(await playwright.request.newContext());
    const id = randomUUID();
    const routes: [string, string][] = [
      ["GET", "/v1/publishing/accounts"],
      ["POST", "/v1/publishing/accounts"],
      ["POST", `/v1/publishing/accounts/${id}/validate`],
      ["DELETE", `/v1/publishing/accounts/${id}`],
      ["POST", "/v1/publishing/oauth/youtube/start"],
      ["GET", `/v1/publishing/selections/${id}`],
      ["GET", "/v1/publishing/platforms"],
      ["GET", "/v1/publishing/connection-forms"],
      ["POST", "/v1/publications"],
      ["GET", "/v1/publications"],
      ["GET", `/v1/publications/${id}`],
      ["GET", `/v1/publications/${id}/events`],
      ["POST", `/v1/publications/${id}/publish`],
      ["POST", `/v1/publications/${id}/cancel`],
      ["POST", `/v1/publications/${id}/targets/${id}/retry`],
      ["POST", `/v1/publications/${id}/targets/${id}/resolve`],
    ];

    for (const [method, path] of routes) {
      const response = await anonymous.send(method, path, method === "GET" ? undefined : {});
      expect(response.status(), `${method} ${path}`).toBe(401);
    }
  });

  test("admin publishing routes refuse ordinary users with 403", async () => {
    for (const [method, path, body] of ADMIN_ROUTES) {
      const response = await owner.creator.call(method, path, body);
      expect(response.status(), `${method} ${path}`).toBe(403);
    }
  });

  test("each admin permission opens only its own routes", async ({ playwright }) => {
    const request = await playwright.request.newContext();
    const admin = await signupWithRole(request, "super_admin");
    const reader = await userWithPermissions(request, admin, ["publishing.read_all"]);
    const editor = await userWithPermissions(request, admin, ["publishing.specs.manage"]);

    const readerSpecs = await reader.call("GET", "/v1/admin/publishing/specs");
    const readerEdit = await reader.call("PATCH", "/v1/admin/publishing/specs/devto", {
      version: 1,
      isEnabled: true,
    });
    const editorMonitor = await editor.call("GET", "/v1/admin/publishing/publications");
    const editorStatistics = await editor.call("GET", "/v1/admin/publishing/statistics");
    const readerMonitor = await reader.call("GET", "/v1/admin/publishing/publications");
    const readerDetail = await reader.call(
      "GET",
      `/v1/admin/publishing/publications/${publication.id}`,
    );

    expect(readerSpecs.status()).toBe(403);
    expect(readerEdit.status()).toBe(403);
    expect(editorMonitor.status()).toBe(403);
    expect(editorStatistics.status()).toBe(403);
    expect(readerMonitor.status()).toBe(200);
    expect(readerDetail.status()).toBe(200);
    const detail = (await readerDetail.json()) as { targets: Record<string, unknown>[] };
    expect(detail.targets.length).toBeGreaterThan(0);
    expect(JSON.stringify(detail)).not.toMatch(/fake-(access|refresh)-/);
  });
});
