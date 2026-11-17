import { type APIRequestContext, expect, type Page, test } from "@playwright/test";

import { expectAccessible, settle, wcagViolations } from "../../support/accessibility.js";
import { signupWithRole } from "../../support/admin.js";
import type { BillingSession } from "../../support/billing.js";
import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { COMPLETION_TIMEOUT_MS } from "../../support/generation.js";
import {
  BINARY_SEARCH_QUERY,
  DNS_QUERY,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  startShortJob,
  statusBadge,
  type Workspace,
} from "../../support/generation-ui.js";
import { PublishingApi } from "../../support/publishing.js";
import { accountLabelOf, seedLabelled } from "../../support/publishing-ui.js";
import { createStudioProject } from "../../support/studio.js";

const SIGNED_IN_PAGES = [
  "/dashboard",
  "/create",
  "/library",
  "/knowledge",
  "/skills",
  "/skills/new",
  "/publications",
  "/studio",
  "/billing",
  "/billing/credits",
  "/billing/history",
  "/billing/plans",
  "/settings/profile",
  "/settings/security",
  "/settings/memory",
  "/settings/voices",
  "/settings/connections",
  "/settings/integrations",
];

test.describe.configure({ mode: "serial", timeout: 900000 });

test.describe("signed-in pages", () => {
  let workspace: Workspace;
  let adminRequest: APIRequestContext;
  let admin: BillingSession;
  let completedJobId: string;
  let reviewJobId: string;
  let shareSlug: string;

  test.beforeAll(async ({ playwright }) => {
    test.setTimeout(FIXTURE_TIMEOUT_MS);
    workspace = await openWorkspace(playwright);
    const { creator } = workspace;
    const publishing = new PublishingApi(creator);
    await publishing.enable(["youtube"]);
    await seedLabelled(publishing, "youtube");
    const [completed, review] = await Promise.all([
      startShortJob(creator, BINARY_SEARCH_QUERY),
      startShortJob(creator, DNS_QUERY, { reviewStoryboard: true }),
    ]);
    reviewJobId = (await creator.waitForJob(review.id, ["awaiting_approval"])).id;
    completedJobId = (await creator.waitForJob(completed.id, ["completed"], COMPLETION_TIMEOUT_MS))
      .id;
    shareSlug = (await creator.createShareLink(completedJobId)).slug;
    adminRequest = await playwright.request.newContext();
    admin = await signupWithRole(adminRequest, "super_admin");
  });

  test.afterAll(async () => {
    await adminRequest.dispose();
    await workspace.close();
  });

  test.beforeEach(async ({ context }) => {
    await configureBrowser(context);
  });

  async function signInCreator(page: Page): Promise<void> {
    await signInAs(page, workspace.creator.session);
  }

  for (const path of SIGNED_IN_PAGES) {
    test(`${path} has no WCAG 2.2 AA violations`, async ({ page }) => {
      await signInCreator(page);
      await expectAccessible(page, path);
    });
  }

  test("the Studio editor has no WCAG 2.2 AA violations", async ({ page }) => {
    const project = await createStudioProject(workspace.creator, "Accessibility check");
    await signInCreator(page);
    await page.goto(`/studio/${project.id}`);
    await expect(
      page.getByRole("heading", { level: 1, name: "Accessibility check" }),
    ).toBeVisible();
    await expect(page.getByRole("region", { name: "Timeline" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Preview" })).toBeVisible();
    await settle(page);
    expect(await wcagViolations(page)).toEqual([]);
  });

  test("the storyboard review on a job page has no WCAG 2.2 AA violations", async ({ page }) => {
    await signInCreator(page);
    await page.goto(`/jobs/${reviewJobId}`);
    await expect(page.getByRole("heading", { name: "Review the storyboard" })).toBeVisible();
    await settle(page);
    expect(await wcagViolations(page)).toEqual([]);
  });

  test("a completed job page with its player has no WCAG 2.2 AA violations", async ({ page }) => {
    await signInCreator(page);
    await page.goto(`/jobs/${completedJobId}`);
    await expect(statusBadge(page, "Completed")).toBeVisible();
    await expect(page.locator("video").first()).toBeVisible();
    await settle(page);
    expect(await wcagViolations(page)).toEqual([]);
  });

  test("the publish composer with a chosen account has no WCAG 2.2 AA violations", async ({
    page,
  }) => {
    await signInCreator(page);
    await page.goto(`/publish/${completedJobId}`);
    await expect(page.getByRole("heading", { name: "Publish your video", level: 1 })).toBeVisible();
    await page.getByRole("checkbox", { name: accountLabelOf("youtube"), exact: true }).check();
    await expect(page.getByRole("region", { name: "YouTube", exact: true })).toBeVisible();
    await settle(page);
    expect(await wcagViolations(page)).toEqual([]);
  });

  test("the public share page has no WCAG 2.2 AA violations", async ({ page }) => {
    await page.goto(`/v/${shareSlug}`);
    await expect(page.locator("video").first()).toBeVisible();
    await settle(page);
    expect(await wcagViolations(page)).toEqual([]);
  });

  test("the admin overview has no WCAG 2.2 AA violations", async ({ page }) => {
    await signInAs(page, admin);
    await expectAccessible(page, "/admin");
  });
});
