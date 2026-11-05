import { randomUUID } from "node:crypto";

import { type APIRequestContext, expect, test } from "@playwright/test";

import { signupWithRole } from "../../support/admin.js";
import type { BillingSession } from "../../support/billing.js";
import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { Creator } from "../../support/generation.js";
import { openAnonymousVisitor } from "../../support/generation-ui.js";
import { PublishingApi } from "../../support/publishing.js";

interface ReportSummary {
  id: string;
  status: string;
  reason: string;
  jobId: string | null;
}

const REPORT_REASON = "Copyright infringement";
const TURNSTILE_TIMEOUT_MS = 20000;

let api: APIRequestContext;
let admin: BillingSession;

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(240000);
  api = await playwright.request.newContext();
  admin = await signupWithRole(api, "super_admin");
});

test.afterAll(async () => {
  await api.dispose();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

async function openReportFor(jobId: string): Promise<ReportSummary> {
  let found: ReportSummary | undefined;
  await expect
    .poll(
      async () => {
        const page = await admin.json<{ items: ReportSummary[] }>(
          await admin.call("GET", "/v1/admin/moderation/reports?status=open&limit=100"),
          200,
        );
        found = page.items.find((item) => item.jobId === jobId);
        return found !== undefined;
      },
      { timeout: 30000, intervals: [500, 1000, 2000] },
    )
    .toBe(true);
  if (found === undefined) throw new Error(`No open report names the video ${jobId}`);
  return found;
}

test("a signed-out visitor reports a shared video and the share page stops working once an admin disables it", async ({
  browser,
  page,
}) => {
  test.setTimeout(240000);
  const owner = await Creator.signup(api);
  const jobId = await new PublishingApi(owner).seedJob(["16:9"]);
  const share = await owner.createShareLink(jobId, { aspect: "16:9" });
  const details = `This copies my course material word for word ${randomUUID().slice(0, 8)}.`;

  const visitor = await openAnonymousVisitor(browser);
  try {
    const opened = await visitor.page.goto(`/v/${share.slug}`);
    expect(opened?.status()).toBe(200);
    await visitor.page.getByRole("button", { name: "Report", exact: true }).click();
    const dialog = visitor.page.getByRole("dialog", { name: "Report this video" });
    await dialog.getByRole("combobox", { name: "Reason" }).selectOption({ label: REPORT_REASON });
    await dialog.getByRole("textbox", { name: "Details", exact: true }).fill(details);
    const send = dialog.getByRole("button", { name: "Send report", exact: true });
    await expect(send).toBeEnabled({ timeout: TURNSTILE_TIMEOUT_MS });
    await send.click();
    await expect(visitor.page.getByRole("dialog", { name: "Report sent" })).toBeVisible();

    const report = await openReportFor(jobId);
    expect(report.reason).toBe("copyright");

    await signInAs(page, admin);
    await page.goto("/admin/moderation");
    const queue = page.getByRole("table", { name: "Content reports" });
    await queue
      .getByRole("link", { name: REPORT_REASON, exact: true })
      .and(page.locator(`[href="/admin/moderation/${report.id}"]`))
      .click();
    await expect(page.getByText(details)).toBeVisible();

    await page.getByRole("button", { name: "Disable share link", exact: true }).click();
    const confirm = page.getByRole("alertdialog", {
      name: "Disable the public link of this video?",
    });
    await confirm
      .getByRole("textbox", { name: "Resolution (optional)" })
      .fill("Confirmed copyright complaint.");
    await confirm.getByRole("button", { name: "Disable share link", exact: true }).click();
    await expect(confirm).toBeHidden();
    await expect(page.getByRole("button", { name: "Unblock share link" })).toBeVisible();

    const blocked = await visitor.page.goto(`/v/${share.slug}`);
    expect(blocked?.status()).toBe(404);
  } finally {
    await visitor.close();
  }
});

test("a visitor's contact message reaches the admin support inbox", async ({ browser, page }) => {
  const subject = `Team credits question ${randomUUID().slice(0, 8)}`;
  const body = "Can several people on my team share one credit balance?";

  const visitor = await openAnonymousVisitor(browser);
  try {
    await visitor.page.goto("/contact");
    const form = visitor.page.getByRole("form", { name: "Contact form" });
    await form.getByRole("textbox", { name: "Name", exact: true }).fill("Asha Visitor");
    await form.getByRole("textbox", { name: "Email", exact: true }).fill("asha@example.com");
    await form.getByRole("textbox", { name: "Subject", exact: true }).fill(subject);
    await form.getByRole("textbox", { name: "Message", exact: true }).fill(body);
    const send = form.getByRole("button", { name: "Send message", exact: true });
    await expect(send).toBeEnabled({ timeout: TURNSTILE_TIMEOUT_MS });
    await send.click();
    await expect(visitor.page.getByRole("status").getByText("Message sent")).toBeVisible();
  } finally {
    await visitor.close();
  }

  await signInAs(page, admin);
  await page.goto("/admin/support");
  const inbox = page.getByRole("table", { name: "Contact messages" });
  await inbox.getByRole("link", { name: subject, exact: true }).click();
  await expect(page.getByText(body)).toBeVisible();
  await expect(page.getByText("asha@example.com")).toBeVisible();
});
