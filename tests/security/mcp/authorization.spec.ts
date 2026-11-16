import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { BillingSession } from "../../support/billing.js";
import { MCP_RESOURCE_URL, McpClient } from "../../support/mcp.js";
import {
  approveConsent,
  authorizationQuery,
  connectOverApi,
  expectOAuthError,
  LOOPBACK_REDIRECT_URI,
  newPkce,
  OAuthClient,
  queryOf,
  REGISTRATIONS_PER_IP_PER_HOUR,
  requestIdOf,
} from "../../support/mcp-oauth.js";
import { FOREIGN_ORIGIN, type Problem } from "../api/support.js";

const SCOPES = ["catalog:read", "videos:read"];
const REVOCATION_TIMEOUT_MS = 30000;
const REUSE_DETECTION_TIMEOUT_MS = 60000;

async function signedUp(session: BillingSession): Promise<BillingSession> {
  await session.signup();
  return session;
}

async function mcpStatus(client: McpClient): Promise<number> {
  return (await client.send("tools/list")).status;
}

async function grantIds(session: BillingSession): Promise<string[]> {
  const page = await session.json<{ items: { id: string; clientId: string }[] }>(
    await session.call("GET", "/v1/integrations/grants?limit=50"),
    200,
  );
  return page.items.map((grant) => grant.clientId);
}

test("an unregistered redirect address is refused on the consent error page, never redirected to", async ({
  request,
}) => {
  const oauth = new OAuthClient(request);
  const client = await oauth.registered();
  for (const redirectUri of [
    "https://evil.example/callback",
    "http://127.0.0.1/elsewhere",
    `${LOOPBACK_REDIRECT_URI}?next=https://evil.example`,
    "http://127.0.0.1.evil.example/callback",
  ]) {
    const response = await oauth.authorize(
      authorizationQuery({
        clientId: client.client_id,
        scopes: SCOPES,
        pkce: newPkce(),
        state: randomUUID(),
        redirectUri,
      }),
    );
    expect(response.status(), redirectUri).toBe(302);
    const location = new URL(response.headers()["location"] ?? "", oauth.baseUrl);
    expect(location.pathname, redirectUri).toBe("/oauth/consent");
    expect(location.searchParams.get("error"), redirectUri).toBe("invalid_redirect_uri");
    expect(location.searchParams.has("request"), redirectUri).toBe(false);
  }
});

test("authorization without PKCE or with plain PKCE is sent back to the client as an error", async ({
  request,
}) => {
  const oauth = new OAuthClient(request);
  const client = await oauth.registered();
  const base = authorizationQuery({
    clientId: client.client_id,
    scopes: SCOPES,
    pkce: newPkce(),
    state: randomUUID(),
  });
  const { code_challenge: challenge, code_challenge_method: method, ...withoutPkce } = base;
  expect(challenge).not.toBe("");
  expect(method).toBe("S256");
  const plainVerifier = newPkce().verifier;

  for (const query of [
    withoutPkce,
    { ...base, code_challenge_method: "plain", code_challenge: plainVerifier },
    { ...withoutPkce, code_challenge: plainVerifier },
    { ...base, code_challenge: "too-short" },
  ]) {
    const response = await oauth.authorize(query);
    expect(response.status()).toBe(302);
    const location = response.headers()["location"] ?? "";
    expect(location.startsWith(`${LOOPBACK_REDIRECT_URI}?`), location).toBe(true);
    const parameters = queryOf(location);
    expect(parameters.get("error")).toBe("invalid_request");
    expect(parameters.get("state")).toBe(base["state"]);
    expect(parameters.has("code")).toBe(false);
  }

  const implicit = await oauth.authorize({ ...base, response_type: "token" });
  expect(queryOf(implicit.headers()["location"] ?? "").get("error")).toBe(
    "unsupported_response_type",
  );
  const otherResource = await oauth.authorize({ ...base, resource: "https://api.motionile.test" });
  expect(queryOf(otherResource.headers()["location"] ?? "").get("error")).toBe("invalid_target");
});

test("the code exchange needs the same redirect address, the right verifier and the MCP resource", async ({
  request,
}) => {
  const session = await signedUp(new BillingSession(request));
  const oauth = new OAuthClient(request);

  for (const tamper of ["redirect", "verifier", "resource"] as const) {
    const client = await oauth.registered();
    const pkce = newPkce();
    const location = await oauth.consentLocation(
      authorizationQuery({ clientId: client.client_id, scopes: SCOPES, pkce, state: randomUUID() }),
    );
    const redirect = await approveConsent(session, requestIdOf(location), SCOPES, 50);
    const code = redirect.get("code") ?? "";
    const form = {
      grant_type: "authorization_code",
      code,
      redirect_uri: tamper === "redirect" ? "http://127.0.0.1/elsewhere" : LOOPBACK_REDIRECT_URI,
      code_verifier: tamper === "verifier" ? newPkce().verifier : pkce.verifier,
      resource: tamper === "resource" ? "https://api.motionile.test" : MCP_RESOURCE_URL,
      client_id: client.client_id,
    };
    await expectOAuthError(
      await oauth.token(form),
      tamper === "resource" ? "invalid_target" : "invalid_grant",
    );
  }
});

test("a replayed authorization code is refused and revokes the grant it created", async ({
  request,
}) => {
  const session = await signedUp(new BillingSession(request));
  const oauth = new OAuthClient(request);
  const client = await oauth.registered();
  const pkce = newPkce();
  const location = await oauth.consentLocation(
    authorizationQuery({ clientId: client.client_id, scopes: SCOPES, pkce, state: randomUUID() }),
  );
  const code = (await approveConsent(session, requestIdOf(location), SCOPES, 50)).get("code") ?? "";
  const tokens = await oauth.exchange(client.client_id, code, pkce);
  const mcp = new McpClient(request, tokens.access_token);
  expect(await mcpStatus(mcp)).toBe(200);
  expect(await grantIds(session)).toContain(client.client_id);

  await expectOAuthError(
    await oauth.exchangeRequest(client.client_id, code, pkce),
    "invalid_grant",
  );

  await expect
    .poll(() => mcpStatus(mcp), { timeout: REVOCATION_TIMEOUT_MS, intervals: [250, 500, 1000] })
    .toBe(401);
  await expectOAuthError(
    await oauth.refresh(client.client_id, tokens.refresh_token),
    "invalid_grant",
  );
  expect(await grantIds(session)).not.toContain(client.client_id);
});

test("refresh tokens rotate, and reusing a rotated one after the grace period revokes the grant", async ({
  request,
}) => {
  test.setTimeout(120000);
  const session = await signedUp(new BillingSession(request));
  const oauth = new OAuthClient(request);
  const { client, tokens } = await connectOverApi(oauth, session, SCOPES);

  const rotated = await oauth.refresh(client.client_id, tokens.refresh_token);
  expect(rotated.status(), await rotated.text()).toBe(200);
  const second = (await rotated.json()) as { access_token: string; refresh_token: string };
  expect(second.refresh_token).not.toBe(tokens.refresh_token);
  const mcp = new McpClient(request, second.access_token);
  expect(await mcpStatus(mcp)).toBe(200);

  await expectOAuthError(
    await oauth.refresh(client.client_id, tokens.refresh_token),
    "invalid_grant",
  );

  await expect
    .poll(
      async () => {
        await oauth.refresh(client.client_id, tokens.refresh_token);
        return mcpStatus(mcp);
      },
      { timeout: REUSE_DETECTION_TIMEOUT_MS, intervals: [1000, 2000] },
    )
    .toBe(401);
  await expectOAuthError(
    await oauth.refresh(client.client_id, second.refresh_token),
    "invalid_grant",
  );
  expect(await grantIds(session)).not.toContain(client.client_id);
});

test("revoking the refresh token through RFC 7009 ends the connection", async ({ request }) => {
  const session = await signedUp(new BillingSession(request));
  const oauth = new OAuthClient(request);
  const { client, tokens } = await connectOverApi(oauth, session, SCOPES);
  const mcp = new McpClient(request, tokens.access_token);
  expect(await mcpStatus(mcp)).toBe(200);

  const revoked = await oauth.revoke(client.client_id, tokens.refresh_token);
  expect(revoked.status(), await revoked.text()).toBe(200);

  await expect
    .poll(() => mcpStatus(mcp), { timeout: REVOCATION_TIMEOUT_MS, intervals: [250, 500, 1000] })
    .toBe(401);
  await expectOAuthError(
    await oauth.refresh(client.client_id, tokens.refresh_token),
    "invalid_grant",
  );
});

test("dynamic client registration is rate limited per address", async ({ request }) => {
  const oauth = new OAuthClient(request);
  for (let index = 0; index < REGISTRATIONS_PER_IP_PER_HOUR; index += 1) {
    const response = await oauth.register();
    expect(response.status(), await response.text()).toBe(201);
  }
  const flooded = await oauth.register();
  expect(flooded.status(), await flooded.text()).toBe(429);
  expect(Number(flooded.headers()["retry-after"])).toBeGreaterThan(0);

  const elsewhere = await new OAuthClient(request).register();
  expect(elsewhere.status()).toBe(201);
});

test("registration refuses redirect addresses that are neither https nor loopback", async ({
  request,
}) => {
  const oauth = new OAuthClient(request);
  for (const redirectUri of [
    "http://evil.example/callback",
    "javascript:alert(1)",
    "https://user:secret@evil.example/callback",
    "https://evil.example/callback#fragment",
  ]) {
    await expectOAuthError(await oauth.register(undefined, [redirectUri]), "invalid_redirect_uri");
  }
});

test("approving or denying a consent request needs the CSRF token and an allowed origin", async ({
  request,
}) => {
  const session = await signedUp(new BillingSession(request));
  const oauth = new OAuthClient(request);
  const client = await oauth.registered();
  const location = await oauth.consentLocation(
    authorizationQuery({
      clientId: client.client_id,
      scopes: SCOPES,
      pkce: newPkce(),
      state: randomUUID(),
    }),
  );
  const requestId = requestIdOf(location);
  const approve = `/v1/oauth/requests/${requestId}/approve`;
  const deny = `/v1/oauth/requests/${requestId}/deny`;
  const body = { scopes: SCOPES, dailyCreditLimit: 10 };

  for (const headers of [
    { "X-CSRF-Token": "" },
    { "X-CSRF-Token": "wrong" },
    { Origin: FOREIGN_ORIGIN },
  ]) {
    expect((await session.call("POST", approve, body, headers)).status()).toBe(403);
    expect((await session.call("POST", deny, undefined, headers)).status()).toBe(403);
  }
  expect(await grantIds(session)).not.toContain(client.client_id);

  const denied = await session.json<{ redirectUrl: string }>(await session.call("POST", deny), 200);
  expect(new URL(denied.redirectUrl).searchParams.get("error")).toBe("access_denied");
  expect(new URL(denied.redirectUrl).searchParams.has("code")).toBe(false);
  expect((await session.call("POST", approve, body)).status()).toBe(404);
});

test("a consent request belongs to the first user who opens it and only grants what was asked", async ({
  request,
}) => {
  const [owner, intruder] = await Promise.all([
    signedUp(new BillingSession(request)),
    signedUp(new BillingSession(request)),
  ]);
  const oauth = new OAuthClient(request);
  const client = await oauth.registered();
  const location = await oauth.consentLocation(
    authorizationQuery({
      clientId: client.client_id,
      scopes: SCOPES,
      pkce: newPkce(),
      state: randomUUID(),
    }),
  );
  const requestId = requestIdOf(location);
  expect((await owner.call("GET", `/v1/oauth/requests/${requestId}`)).status()).toBe(200);

  const stolen = await intruder.call("POST", `/v1/oauth/requests/${requestId}/approve`, {
    scopes: SCOPES,
    dailyCreditLimit: 10,
  });
  expect(stolen.status()).toBe(404);
  expect(((await stolen.json()) as Problem).code).toBe("oauth_request_not_found");

  const widened = await owner.call("POST", `/v1/oauth/requests/${requestId}/approve`, {
    scopes: [...SCOPES, "videos:create"],
    dailyCreditLimit: 10,
  });
  expect(widened.status()).toBe(422);
  expect(((await widened.json()) as Problem).code).toBe("scope_not_requested");
  expect(await grantIds(owner)).not.toContain(client.client_id);
});
