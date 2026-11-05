import { createHash, randomBytes, randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { authOrigin, configureBrowser, registerApi } from "../../support/browser-auth.js";

const REDIRECT_URI = "http://127.0.0.1/callback";
const MCP_RESOURCE = process.env["MCP_RESOURCE_URL"] ?? "https://mcp.localhost/mcp";

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a user creates an API key, sees it once and revokes it", async ({ page }) => {
  const name = `Script ${randomUUID().slice(0, 8)}`;
  await registerApi(page);

  await page.goto("/settings/integrations");
  await expect(page.getByRole("heading", { name: "Integrations", level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: "No API keys" })).toBeVisible();

  await page.getByRole("button", { name: "Create API key", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Create an API key" });
  await dialog.getByRole("textbox", { name: "Name", exact: true }).fill(name);
  await dialog.getByRole("button", { name: "Create key", exact: true }).click();

  const reveal = page.getByRole("dialog", { name: "Copy your API key" });
  const key = reveal.getByRole("textbox", { name: "API key", exact: true });
  await expect(key).toHaveValue(/^mtl_[A-Za-z0-9]+_[A-Za-z0-9_-]+$/);
  await expect(reveal.getByRole("note", { name: "Shown once" })).toBeVisible();
  const secret = await key.inputValue();
  await reveal.getByRole("button", { name: "Done", exact: true }).click();

  const keys = page.getByRole("table", { name: "API keys" });
  await expect(keys.getByText(name, { exact: true })).toBeVisible();
  await expect(page.getByText(secret)).toHaveCount(0);

  await keys.getByRole("button", { name: `Revoke the key ${name}`, exact: true }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Revoke key", exact: true })
    .click();
  await expect(keys.getByText(name, { exact: true })).toHaveCount(0);
});

test("a user approves an MCP client with a permission unticked and a daily limit", async ({
  page,
}) => {
  const clientName = `Test assistant ${randomUUID().slice(0, 8)}`;
  await registerApi(page);

  const registration = await page.request.post(`${authOrigin}/v1/oauth/register`, {
    data: {
      client_name: clientName,
      redirect_uris: [REDIRECT_URI],
      token_endpoint_auth_method: "none",
      grant_types: ["authorization_code", "refresh_token"],
    },
  });
  expect(registration.status()).toBe(201);
  const { client_id: clientId } = (await registration.json()) as { client_id: string };

  const verifier = randomBytes(32).toString("base64url");
  const challenge = createHash("sha256").update(verifier).digest("base64url");
  const state = randomUUID();
  const authorize = await page.request.get(`${authOrigin}/v1/oauth/authorize`, {
    params: {
      client_id: clientId,
      redirect_uri: REDIRECT_URI,
      response_type: "code",
      code_challenge: challenge,
      code_challenge_method: "S256",
      resource: MCP_RESOURCE,
      scope: "catalog:read videos:read credits:read",
      state,
    },
    maxRedirects: 0,
  });
  expect(authorize.status()).toBe(302);
  const consentUrl = authorize.headers()["location"] ?? "";
  expect(new URL(consentUrl, authOrigin).pathname).toBe("/oauth/consent");

  const received: { url: URL | null } = { url: null };
  await page.route(`${REDIRECT_URI}**`, async (route) => {
    received.url = new URL(route.request().url());
    await route.fulfill({ status: 200, contentType: "text/plain", body: "ok" });
  });

  await page.goto(consentUrl);
  await expect(
    page.getByRole("heading", { name: `Connect ${clientName} to Motionile`, level: 1 }),
  ).toBeVisible();
  await expect(page.getByRole("note", { name: "Unverified app" })).toBeVisible();
  await expect(page.getByRole("note", { name: "App on this device" })).toBeVisible();

  const permissions = page.getByRole("group", { name: `${clientName} asks to:` });
  const boxes = permissions.getByRole("checkbox");
  await expect(boxes).toHaveCount(3);
  for (const box of await boxes.all()) {
    if ((await box.getAttribute("aria-checked")) !== "true") await box.click();
  }
  await boxes.last().click();
  await expect(boxes.last()).toHaveAttribute("aria-checked", "false");

  await page.getByRole("spinbutton", { name: "Daily credit limit" }).fill("40");
  await page.getByRole("button", { name: "Approve", exact: true }).click();

  await expect.poll(() => received.url?.searchParams.get("state") ?? null).toBe(state);
  expect(received.url?.searchParams.get("code")).toBeTruthy();

  await page.goto("/settings/integrations");
  const clients = page.getByRole("table", { name: "Connected assistants" });
  await expect(clients.getByText(clientName, { exact: true })).toBeVisible();
  await expect(clients.getByText("40", { exact: true })).toBeVisible();
  await expect(
    clients.getByRole("list", { name: `Permissions of ${clientName}` }).getByRole("listitem"),
  ).toHaveCount(2);

  await clients.getByRole("button", { name: `Disconnect ${clientName}`, exact: true }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Disconnect", exact: true })
    .click();
  await expect(clients.getByText(clientName, { exact: true })).toHaveCount(0);
});

test("a visitor sends a message through the contact form", async ({ page }) => {
  await page.goto("/contact");
  const form = page.getByRole("form", { name: "Contact form" });
  await form.getByRole("textbox", { name: "Name", exact: true }).fill("Asha Visitor");
  await form.getByRole("textbox", { name: "Email", exact: true }).fill("asha@example.com");
  await form.getByRole("textbox", { name: "Subject", exact: true }).fill("Question about plans");
  await form
    .getByRole("textbox", { name: "Message", exact: true })
    .fill("Can I share credits with my team?");
  const send = form.getByRole("button", { name: "Send message", exact: true });
  await expect(send).toBeEnabled({ timeout: 20000 });
  await send.click();
  await expect(page.getByRole("status").getByText("Message sent")).toBeVisible();
});
