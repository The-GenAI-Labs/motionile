import { randomUUID } from "node:crypto";

import { type APIRequestContext, expect, test } from "@playwright/test";

import { configureBrowser, registerApi } from "../../support/browser-auth.js";
import { challengeOf, McpClient, toolsFor } from "../../support/mcp.js";

const KEY_SCOPES = ["catalog:read", "videos:read"];

let api: APIRequestContext;

test.beforeAll(async ({ playwright }) => {
  api = await playwright.request.newContext();
});

test.afterAll(async () => {
  await api.dispose();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("an API key created in settings works against MCP within its permissions until it is revoked", async ({
  page,
}) => {
  const name = `Script ${randomUUID().slice(0, 8)}`;
  await registerApi(page);

  await page.goto("/settings/integrations");
  await page.getByRole("button", { name: "Create API key", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Create an API key" });
  await dialog.getByRole("textbox", { name: "Name", exact: true }).fill(name);
  const permissions = dialog.getByRole("group", { name: "Permissions" });
  await permissions.getByRole("checkbox", { name: "Browse the catalog", exact: true }).check();
  await permissions.getByRole("checkbox", { name: "See your videos", exact: true }).check();
  await permissions.getByRole("checkbox", { name: "See your credits", exact: true }).uncheck();
  await dialog.getByRole("button", { name: "Create key", exact: true }).click();

  const reveal = page.getByRole("dialog", { name: "Copy your API key" });
  const field = reveal.getByRole("textbox", { name: "API key", exact: true });
  await expect(field).toHaveValue(/^mtl_[A-Za-z0-9]+_[A-Za-z0-9_-]+$/);
  const key = await field.inputValue();
  await reveal.getByRole("button", { name: "Done", exact: true }).click();
  const keys = page.getByRole("table", { name: "API keys" });
  await expect(keys.getByText(name, { exact: true })).toBeVisible();
  await expect(page.getByText(key)).toHaveCount(0);

  const mcp = new McpClient(api, key);
  expect(await mcp.toolNames()).toEqual(toolsFor(KEY_SCOPES));
  const categories = await mcp.callTool("list_categories");
  expect(categories.isError, JSON.stringify(categories.raw)).toBe(false);
  const videos = await mcp.callTool("list_videos");
  expect(videos.isError, JSON.stringify(videos.raw)).toBe(false);
  expect(videos.structured["videos"]).toEqual([]);

  const credits = await mcp.send("tools/call", { name: "get_credits", arguments: {} });
  expect(credits.status).toBe(403);
  expect(challengeOf(credits.headers)).toMatchObject({
    error: "insufficient_scope",
    scope: "credits:read",
  });

  await expect(
    keys.getByRole("list", { name: `Permissions of ${name}` }).getByRole("listitem"),
  ).toHaveCount(KEY_SCOPES.length);

  await keys.getByRole("button", { name: `Revoke the key ${name}`, exact: true }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Revoke key", exact: true })
    .click();
  await expect(keys.getByText(name, { exact: true })).toHaveCount(0);

  await expect
    .poll(async () => (await mcp.send("tools/list")).status, { timeout: 30000 })
    .toBe(401);
});
