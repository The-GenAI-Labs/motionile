import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { Creator } from "../../support/generation.js";
import { PublishingApi, type SeededAccount } from "../../support/publishing.js";
import {
  accountLabelOf,
  checkAndEstimate,
  openAs,
  pickAccounts,
  publicationIdFromUrl,
  seedLabelled,
} from "../../support/publishing-ui.js";

test.describe.configure({ mode: "serial", timeout: 300000 });

test.describe("scheduling a publication and cancelling it", () => {
  let creator: Creator;
  let api: PublishingApi;
  let jobId: string;
  let x: SeededAccount;

  test.beforeAll(async ({ playwright }) => {
    creator = await Creator.funded(await playwright.request.newContext());
    api = new PublishingApi(creator);
    await api.enable(["x"]);
    x = await seedLabelled(api, "x");
    jobId = await api.seedJob(["16:9", "9:16", "1:1"]);
  });

  test.beforeEach(async ({ context }) => {
    await configureBrowser(context);
  });

  test("a publication scheduled for later reserves credits, posts nothing and can be cancelled", async ({
    page,
  }) => {
    const before = await creator.session.wallet();
    await openAs(page, creator);
    await page.goto(`/publish/${jobId}`);
    await pickAccounts(page, ["x"]);
    await expect(
      page.getByRole("checkbox", { name: accountLabelOf("x"), exact: true }),
    ).toBeChecked();
    await page.getByLabel("Text for every video platform").fill("Scheduled hello from Motionile");
    await page.getByRole("button", { name: "Apply to all" }).click();
    await page.getByRole("radio", { name: "Schedule for later" }).check();
    await expect(page.getByLabel("Date and time")).not.toHaveValue("");

    await checkAndEstimate(page);
    await page.getByRole("button", { name: "Schedule publication" }).click();

    const publicationId = await publicationIdFromUrl(page);
    await expect(page.getByText("Scheduled", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("Scheduled for", { exact: false })).toBeVisible();
    const scheduled = await api.get(publicationId);
    expect(scheduled.status).toBe("scheduled");
    expect(scheduled.scheduledAt).not.toBeNull();
    expect((await api.calls("x", x.id)).filter((call) => call.stage === "publish")).toEqual([]);

    await page.getByRole("button", { name: "Cancel publication" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Yes, cancel it" }).click();

    await expect(
      page.getByText("This publication was cancelled and nothing was posted."),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "Cancel publication" })).toHaveCount(0);
    expect((await api.get(publicationId)).status).toBe("cancelled");
    expect((await creator.session.wallet()).reserved).toBe(before.reserved);
    expect((await api.calls("x", x.id)).filter((call) => call.stage === "publish")).toEqual([]);
  });

  test("a time in the past is refused when the publication is created", async () => {
    const past = new Date(Date.now() - 3_600_000).toISOString();

    const response = await api.createPublication(jobId, [{ accountId: x.id, caption: "Late" }], {
      scheduledAt: past,
    });

    expect([409, 422]).toContain(response.status());
  });

  test("a cancelled publication cannot be published or cancelled again", async () => {
    const draft = await api.draft(jobId, [{ accountId: x.id, caption: "Never posted" }]);
    expect((await api.cancel(draft.id)).status()).toBe(200);

    const publish = await api.publishRequest(draft.id);
    const again = await api.cancel(draft.id);

    expect(publish.status()).toBe(409);
    expect(again.status()).toBe(409);
  });
});
