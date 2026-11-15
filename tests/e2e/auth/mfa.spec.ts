import { expect, type Locator, type Page, test } from "@playwright/test";

import { wcagViolations } from "../../support/accessibility.js";
import {
  authOrigin,
  configureBrowser,
  email,
  fakeOAuth,
  gotoAfterLogout,
  logoutApi,
  registerApi,
  signIn,
} from "../../support/browser-auth.js";
import { codeAfter, currentStep, totpCode } from "../../support/totp.js";

const RECOVERY_CODE_COUNT = 10;
const TICKET_ATTEMPTS = 5;
const DISTANT_STEPS = 1000;

interface Enrolment {
  secret: string;
  step: number;
  recoveryCodes: string[];
}

test.describe.configure({ timeout: 240000 });

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

function mfaSection(page: Page): Locator {
  return page.getByRole("region", { name: "Two-step verification" });
}

async function enrol(page: Page): Promise<Enrolment> {
  await page.goto("/settings/security");
  const section = mfaSection(page);
  await section.getByRole("button", { name: "Set up two-step verification", exact: true }).click();
  await expect(
    section.getByRole("img", { name: "QR code to scan with your authenticator app" }),
  ).toBeVisible();
  const secret = await section
    .getByRole("textbox", { name: "Setup key", exact: true })
    .inputValue();
  expect(await wcagViolations(page)).toEqual([]);
  const step = currentStep();
  await section
    .getByRole("textbox", { name: "Authentication code", exact: true })
    .fill(totpCode(secret, step));
  await section.getByRole("button", { name: "Turn on two-step verification", exact: true }).click();
  const list = section.getByRole("list", { name: "Recovery codes" });
  await expect(list.getByRole("listitem")).toHaveCount(RECOVERY_CODE_COUNT);
  const recoveryCodes = await list.getByRole("listitem").allTextContents();
  const done = section.getByRole("button", { name: "Done", exact: true });
  await expect(done).toBeDisabled();
  await section
    .getByRole("checkbox", { name: "I saved my recovery codes somewhere safe", exact: true })
    .check();
  await done.click();
  await expect(section.getByText("Recovery codes left", { exact: true })).toBeVisible();
  await expect(list).toHaveCount(0);
  return { secret, step, recoveryCodes };
}

async function submitCode(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Verify and sign in", exact: true }).click();
}

async function enterAuthenticatorCode(page: Page, code: string): Promise<void> {
  await page.getByRole("textbox", { name: "Authentication code", exact: true }).fill(code);
  await submitCode(page);
}

async function enterRecoveryCode(page: Page, code: string): Promise<void> {
  await page.getByRole("button", { name: "Use a recovery code", exact: true }).click();
  await page.getByRole("textbox", { name: "Recovery code", exact: true }).fill(code);
  await submitCode(page);
}

async function providerSignIn(page: Page, identifier: string): Promise<void> {
  const href = await page
    .getByRole("link", { name: "Continue with Google", exact: true })
    .getAttribute("href");
  expect(href).not.toBeNull();
  const start = await page.request.get(new URL(href ?? "", authOrigin).toString(), {
    maxRedirects: 0,
  });
  expect(start.status()).toBe(302);
  const authorization = new URL(start.headers()["location"] ?? "", authOrigin);
  authorization.searchParams.set("email", identifier);
  await page.goto(authorization.toString());
}

test("an enrolled user needs a second factor for every password sign-in", async ({ page }) => {
  const identifier = await registerApi(page);
  const { secret, step, recoveryCodes } = await enrol(page);
  const [firstCode] = recoveryCodes;
  expect(firstCode).toMatch(/^[2-9a-hjkmnp-z]{4}-[2-9a-hjkmnp-z]{4}-[2-9a-hjkmnp-z]{2}$/);

  await logoutApi(page);
  await gotoAfterLogout(page, "/login?next=%2Fsettings%2Fsecurity");
  await signIn(page, identifier);
  await expect(page).toHaveURL(/\/login\/mfa\?next=%2Fsettings%2Fsecurity$/);
  await expect(
    page.getByRole("heading", { level: 1, name: "Two-step verification" }),
  ).toBeVisible();
  expect(await wcagViolations(page)).toEqual([]);
  await enterRecoveryCode(page, (firstCode ?? "").toUpperCase());
  await expect(page).toHaveURL(/\/settings\/security$/);
  await expect(mfaSection(page).getByText("9", { exact: true })).toBeVisible();

  await logoutApi(page);
  await gotoAfterLogout(page, "/login");
  await signIn(page, identifier);
  await expect(page).toHaveURL(/\/login\/mfa\?next=%2Fdashboard$/);
  await enterRecoveryCode(page, firstCode ?? "");
  await expect(page.getByText("That code did not work. Check it and try again.")).toBeVisible();
  await expect(page).toHaveURL(/\/login\/mfa/);

  await page.goto("/login/mfa?next=https%3A%2F%2Fevil.test%2F");
  await enterAuthenticatorCode(page, await codeAfter(secret, step));
  await expect(page).toHaveURL(/\/dashboard$/);
  expect(new URL(page.url()).origin).toBe(new URL(authOrigin).origin);
});

test("a provider sign-in stops at the challenge and a burnt ticket returns to sign-in", async ({
  page,
}) => {
  const identifier = email();
  await page.goto("/login");
  await fakeOAuth(page, identifier);
  const { secret, step } = await enrol(page);

  await logoutApi(page);
  await gotoAfterLogout(page, "/login?next=%2Flibrary");
  await providerSignIn(page, identifier);
  await expect(page).toHaveURL(/\/login\/mfa\?next=%2Flibrary$/);
  const wrongCode = totpCode(secret, step + DISTANT_STEPS);
  for (let attempt = 1; attempt < TICKET_ATTEMPTS; attempt += 1) {
    await enterAuthenticatorCode(page, wrongCode);
    await expect(page.getByText("That code did not work. Check it and try again.")).toBeVisible();
  }
  await enterAuthenticatorCode(page, wrongCode);
  await expect(page).toHaveURL(/\/login\?reason=mfa_expired&next=%2Flibrary$/);
  await expect(
    page.getByText("Your two-step verification expired. Sign in again to continue."),
  ).toBeVisible();

  await providerSignIn(page, identifier);
  await expect(page).toHaveURL(/\/login\/mfa\?next=%2Flibrary$/);
  await enterAuthenticatorCode(page, await codeAfter(secret, step));
  await expect(page).toHaveURL(/\/library$/);
});
