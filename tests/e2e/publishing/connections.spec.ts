import { randomBytes } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { Creator } from "../../support/generation.js";
import { FAKE_PLATFORM_ORIGIN, PublishingApi } from "../../support/publishing.js";
import { openAs } from "../../support/publishing-ui.js";

const CONNECTIONS = "/settings/connections";

function secret(label: string): string {
  return `${label}-${randomBytes(8).toString("hex")}`;
}

async function simulatePlatform(
  page: Page,
  answer: (redirectUri: string, state: string) => string,
): Promise<void> {
  await page.route(`${FAKE_PLATFORM_ORIGIN}/**`, async (route) => {
    const authorize = new URL(route.request().url());
    const redirectUri = authorize.searchParams.get("redirect_uri") ?? "";
    const state = authorize.searchParams.get("state") ?? "";
    await route.fulfill({ status: 302, headers: { location: answer(redirectUri, state) } });
  });
}

function callbackUrl(redirectUri: string, parameters: Record<string, string>): string {
  const target = new URL(redirectUri);
  for (const [name, value] of Object.entries(parameters)) target.searchParams.set(name, value);
  return target.toString();
}

test.describe.configure({ mode: "serial" });

test.describe("connecting accounts in the browser", () => {
  let creator: Creator;
  let api: PublishingApi;

  test.beforeAll(async ({ playwright }) => {
    creator = await Creator.signup(await playwright.request.newContext());
    api = new PublishingApi(creator);
    await api.enable(["youtube", "x", "devto", "wordpress"]);
  });

  test.beforeEach(async ({ context, page }) => {
    await configureBrowser(context);
    await openAs(page, creator);
    await page.goto(CONNECTIONS);
    await expect(page.getByRole("heading", { name: "Connections", level: 1 })).toBeVisible();
  });

  test("the platforms that are switched on offer a connect button", async ({ page }) => {
    for (const name of ["YouTube", "X", "DEV Community", "WordPress"]) {
      await expect(
        page
          .getByRole("article", { name, exact: true })
          .getByRole("button", { name: `Connect ${name}` }),
      ).toBeVisible();
    }
  });

  test("a rejected API key keeps the form open and connects nothing", async ({ page }) => {
    await page.getByRole("button", { name: "Connect DEV Community" }).click();
    const dialog = page.getByRole("dialog", { name: "Connect DEV Community" });
    await dialog.getByLabel("API key").fill("invalid");

    await dialog.getByRole("button", { name: "Verify and connect" }).click();

    await expect(dialog.getByRole("alert")).toBeVisible();
    await expect(dialog).toBeVisible();
    expect(await api.accounts()).toEqual([]);
  });

  test("a valid API key is verified and the account appears with its status", async ({ page }) => {
    await page.getByRole("button", { name: "Connect DEV Community" }).click();
    const dialog = page.getByRole("dialog", { name: "Connect DEV Community" });
    await dialog.getByLabel("API key").fill(secret("devto-key"));

    await dialog.getByRole("button", { name: "Verify and connect" }).click();

    await expect(dialog).toBeHidden();
    const card = page.getByRole("article", { name: /^DEV Community @fake_/ });
    await expect(card).toBeVisible();
    await expect(card.getByText("Connected", { exact: true })).toBeVisible();
    expect((await api.accounts()).map((account) => account.platform)).toEqual(["devto"]);
  });

  test("a site address that points inside the network is refused before anything is stored", async ({
    page,
  }) => {
    await page.getByRole("button", { name: "Connect WordPress" }).click();
    const dialog = page.getByRole("dialog", { name: "Connect WordPress" });
    await dialog.getByLabel("Site address").fill("https://169.254.169.254/");
    await dialog.getByLabel("WordPress username").fill("editor");
    await dialog.getByLabel("Application password").fill("abcd efgh ijkl mnop");

    await dialog.getByRole("button", { name: "Verify and connect" }).click();

    await expect(
      dialog.getByRole("alert").or(dialog.getByText(/public domain name|IP address/)),
    ).toBeVisible();
    expect((await api.accounts()).map((account) => account.platform)).toEqual(["devto"]);
  });

  test("a WordPress site connects with its address, user name and application password", async ({
    page,
  }) => {
    await page.getByRole("button", { name: "Connect WordPress" }).click();
    const dialog = page.getByRole("dialog", { name: "Connect WordPress" });
    await dialog.getByLabel("Site address").fill("https://blog.example.com");
    await dialog.getByLabel("WordPress username").fill("editor");
    await dialog.getByLabel("Application password").fill(secret("app-password"));

    await dialog.getByRole("button", { name: "Verify and connect" }).click();

    await expect(dialog).toBeHidden();
    await expect(page.getByRole("article", { name: /^WordPress @fake_/ })).toBeVisible();
  });

  test("an OAuth platform connects through the authorization redirect and the callback", async ({
    page,
  }) => {
    await simulatePlatform(page, (redirectUri, state) =>
      callbackUrl(redirectUri, { code: secret("code"), state }),
    );

    await page.getByRole("button", { name: "Connect YouTube" }).click();

    await expect(page).toHaveURL(/\/settings\/connections\?.*result=connected/);
    await expect(page.getByText("YouTube is connected.", { exact: false })).toBeVisible();
    await expect(page.getByRole("article", { name: /^YouTube @fake_/ })).toBeVisible();
  });

  test("denying access at the platform connects nothing and says so", async ({ page }) => {
    await simulatePlatform(page, (redirectUri, state) =>
      callbackUrl(redirectUri, { error: "access_denied", state }),
    );

    await page.getByRole("button", { name: "Connect X" }).click();

    await expect(page).toHaveURL(/result=denied/);
    await expect(
      page.getByText("You chose not to give Motionile access to X", { exact: false }),
    ).toBeVisible();
    expect((await api.accounts()).filter((account) => account.platform === "x")).toEqual([]);
  });

  test("an authorization the platform refuses reports a failure and stores nothing", async ({
    page,
  }) => {
    await simulatePlatform(page, (redirectUri, state) =>
      callbackUrl(redirectUri, { code: "denied", state }),
    );

    await page.getByRole("button", { name: "Connect X" }).click();

    await expect(page).toHaveURL(/result=failed/);
    await expect(page.getByRole("alert").filter({ hasText: "X was not connected" })).toBeVisible();
    expect((await api.accounts()).filter((account) => account.platform === "x")).toEqual([]);
  });

  test("an account can be checked on demand", async ({ page }) => {
    const card = page.getByRole("article", { name: /^YouTube @fake_/ });

    await card.getByRole("button", { name: /^Check now \(YouTube .*\)$/ }).click();

    await expect(page.getByText(/is working/).first()).toBeVisible();
  });

  test("disconnecting asks first, deletes the stored credentials and removes the account", async ({
    page,
  }) => {
    const youtube = (await api.accounts()).find((account) => account.platform === "youtube");
    if (youtube === undefined) throw new Error("YouTube was not connected by the earlier test");
    expect(await api.credentialsStored(youtube.id)).toBe(true);
    const card = page.getByRole("article", { name: /^YouTube @fake_/ });

    await card.getByRole("button", { name: /^Disconnect YouTube/ }).click();
    const confirm = page.getByRole("alertdialog", { name: /^Disconnect YouTube/ });
    await expect(confirm.getByText(/delete the access it stored/)).toBeVisible();
    await confirm.getByRole("button", { name: "Disconnect", exact: true }).click();

    await expect(confirm).toBeHidden();
    await expect(page.getByRole("article", { name: /^YouTube @fake_/ })).toHaveCount(0);
    expect(await api.credentialsStored(youtube.id)).toBe(false);
    expect((await api.accounts()).map((account) => account.platform)).not.toContain("youtube");
  });
});
