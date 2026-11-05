import { randomUUID } from "node:crypto";

import { expect, type Page } from "@playwright/test";

import { authOrigin } from "./browser-auth.js";
import { CONSENT_SCOPE_LABELS, type McpScope } from "./mcp.js";
import {
  authorizationQuery,
  LOOPBACK_REDIRECT_URI,
  newPkce,
  type OAuthClient,
  type RegisteredClient,
  type TokenSet,
} from "./mcp-oauth.js";

export interface BrowserConsent {
  clientName: string;
  requested: readonly McpScope[];
  approved: readonly McpScope[];
  dailyCreditLimit: number;
}

export interface BrowserConnection {
  client: RegisteredClient;
  tokens: TokenSet;
}

export async function connectInBrowser(
  page: Page,
  oauth: OAuthClient,
  consent: BrowserConsent,
): Promise<BrowserConnection> {
  const client = await oauth.registered(consent.clientName);
  const pkce = newPkce();
  const state = randomUUID();
  const received: { url: URL | null } = { url: null };
  const callback = `${LOOPBACK_REDIRECT_URI}**`;
  await page.route(callback, async (route) => {
    received.url = new URL(route.request().url());
    await route.fulfill({ status: 200, contentType: "text/plain", body: "connected" });
  });
  const query = new URLSearchParams(
    authorizationQuery({ clientId: client.client_id, scopes: consent.requested, pkce, state }),
  );
  await page.goto(`${authOrigin}/v1/oauth/authorize?${query.toString()}`);
  await expect(page).toHaveURL(/\/oauth\/consent\?request=/);
  await expect(
    page.getByRole("heading", { name: `Connect ${consent.clientName} to Motionile`, level: 1 }),
  ).toBeVisible();
  await expect(page.getByRole("note", { name: "Unverified app" })).toBeVisible();

  const permissions = page.getByRole("group", { name: `${consent.clientName} asks to:` });
  await expect(permissions.getByRole("checkbox")).toHaveCount(consent.requested.length);
  for (const scope of consent.requested) {
    const box = permissions.getByRole("checkbox", {
      name: CONSENT_SCOPE_LABELS[scope],
      exact: true,
    });
    await box.setChecked(consent.approved.includes(scope));
  }
  for (const scope of consent.requested) {
    await expect(
      permissions.getByRole("checkbox", { name: CONSENT_SCOPE_LABELS[scope], exact: true }),
    ).toHaveAttribute("aria-checked", consent.approved.includes(scope) ? "true" : "false");
  }
  await page
    .getByRole("spinbutton", { name: "Daily credit limit" })
    .fill(String(consent.dailyCreditLimit));
  await page.getByRole("button", { name: "Approve", exact: true }).click();

  await expect.poll(() => received.url?.searchParams.get("state") ?? null).toBe(state);
  await page.unroute(callback);
  const code = received.url?.searchParams.get("code");
  if (code === null || code === undefined) throw new Error("The consent did not return a code");
  return { client, tokens: await oauth.exchange(client.client_id, code, pkce) };
}
