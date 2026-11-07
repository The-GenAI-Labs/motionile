import { type APIRequestContext, expect, test } from "@playwright/test";

import { signupWithRole } from "../../support/admin.js";
import type { BillingSession } from "../../support/billing.js";
import { authOrigin, configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { PLANNING_TIMEOUT_MS } from "../../support/generation.js";
import { FIXTURE_TIMEOUT_MS, openWorkspace, type Workspace } from "../../support/generation-ui.js";
import { heldJob, SafetyAdminApi, trustJob } from "../../support/trust.js";
import { heldPanel, resolveReviewInAdmin } from "../../support/trust-ui.js";

const APPROVAL_NOTES = "A plain question about hash maps.";
const REJECTION_NOTES = "Harassing wording in the request.";

let workspace: Workspace;
let adminRequest: APIRequestContext;
let admin: BillingSession;
let reviews: SafetyAdminApi;

test.describe.configure({ mode: "serial", timeout: 600000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
  adminRequest = await playwright.request.newContext();
  admin = await signupWithRole(adminRequest, "super_admin");
  reviews = new SafetyAdminApi(admin);
});

test.afterAll(async () => {
  await workspace.close();
  await adminRequest.dispose();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("an admin approves a held request and the creator's video continues", async ({
  page,
  browser,
}) => {
  const { creator } = workspace;
  const held = await heldJob(creator, "How does a hash map handle collisions?");
  expect(held.hold?.reason).toBe("safety_review");
  await signInAs(page, creator.session);
  await page.goto(`/jobs/${held.id}`);
  await expect(heldPanel(page)).toBeVisible();

  const adminContext = await browser.newContext({ baseURL: authOrigin, ignoreHTTPSErrors: true });
  await configureBrowser(adminContext);
  const adminPage = await adminContext.newPage();
  await signInAs(adminPage, admin);
  await adminPage.goto("/admin/safety");
  await expect(adminPage.getByRole("table", { name: "Safety reviews" })).toBeVisible();
  const review = await reviews.reviewOfJob(held.id);
  expect(review.isRestricted).toBe(false);
  await resolveReviewInAdmin(adminPage, review.id, "Approve", APPROVAL_NOTES);
  await adminContext.close();

  const resolved = await reviews.review(review.id);
  expect(resolved.status()).toBe(200);
  const detail = (await resolved.json()) as { status: string; notes: string | null };
  expect(detail.status).toBe("approved");
  expect(detail.notes).toBe(APPROVAL_NOTES);
  const released = await creator.waitForJob(
    held.id,
    ["awaiting_approval"],
    PLANNING_TIMEOUT_MS * 2,
  );
  expect(released.errorCode).toBeNull();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Review the storyboard" })).toBeVisible({
    timeout: PLANNING_TIMEOUT_MS,
  });
  await expect(heldPanel(page)).toHaveCount(0);
  expect((await creator.cancel(held.id)).status()).toBe(202);
});

test("an admin rejects a held request and the creator's credits are returned", async ({ page }) => {
  const { creator } = workspace;
  const held = await heldJob(creator, "Explain how DNS resolves a name.");
  const review = await reviews.reviewOfJob(held.id);
  await signInAs(page, admin);

  await resolveReviewInAdmin(page, review.id, "Reject", REJECTION_NOTES);

  const failed = await creator.waitForJob(held.id, ["failed"]);
  expect(failed.errorCode).toBe("safety_review_rejected");
  expect((await trustJob(creator, held.id)).hold).toBeNull();
  const wallet = await creator.session.wallet();
  expect(wallet.reserved).toBe(0);
});
