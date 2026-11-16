import { createHmac, randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { signupWithRole } from "../../support/admin.js";
import { BillingSession } from "../../support/billing.js";
import {
  authorizationQuery,
  connectOverApi,
  expectOAuthError,
  newPkce,
  OAUTH_API_ORIGIN,
  OAuthClient,
  readConsent,
  requestIdOf,
} from "../../support/mcp-oauth.js";

const JWT_BEARER = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer";
const TOKEN_ENDPOINT = `${OAUTH_API_ORIGIN}/v1/oauth/token`;
const WIDE_SCOPES = ["catalog:read", "videos:read", "videos:create"];

interface AdminClient {
  id: string;
  clientId: string;
  allowedScopes: string[] | null;
}

function base64url(value: string | Buffer): string {
  return Buffer.from(value).toString("base64url");
}

function assertionClaims(clientId: string): Record<string, unknown> {
  const now = Math.floor(Date.now() / 1000);
  return {
    iss: clientId,
    sub: clientId,
    aud: TOKEN_ENDPOINT,
    iat: now,
    exp: now + 60,
    jti: randomUUID(),
  };
}

function hmacAssertion(clientId: string): string {
  const unsigned = `${base64url(JSON.stringify({ alg: "HS256", typ: "JWT" }))}.${base64url(JSON.stringify(assertionClaims(clientId)))}`;
  return `${unsigned}.${base64url(createHmac("sha256", clientId).update(unsigned).digest())}`;
}

function unsignedAssertion(clientId: string): string {
  return `${base64url(JSON.stringify({ alg: "none" }))}.${base64url(JSON.stringify(assertionClaims(clientId)))}.`;
}

async function signedUp(session: BillingSession): Promise<BillingSession> {
  await session.signup();
  return session;
}

async function adminClient(admin: BillingSession, clientId: string): Promise<AdminClient> {
  const page = await admin.json<{ items: AdminClient[] }>(
    await admin.call(
      "GET",
      `/v1/admin/integrations/clients?query=${encodeURIComponent(clientId)}&limit=5`,
    ),
    200,
  );
  const found = page.items.find((item) => item.clientId === clientId);
  if (found === undefined) throw new Error("The registered client is not listed for the admin");
  return found;
}

test("the metadata advertises private_key_jwt with asymmetric signature algorithms only", async ({
  request,
}) => {
  const metadata = await new OAuthClient(request).metadata();

  expect(metadata["token_endpoint_auth_methods_supported"]).toContain("private_key_jwt");
  expect(metadata["token_endpoint_auth_signing_alg_values_supported"]).toEqual([
    "ES256",
    "RS256",
    "EdDSA",
  ]);
});

test("forged, symmetric and unsigned client assertions are refused with an OAuth error body", async ({
  request,
}) => {
  const oauth = new OAuthClient(request);
  const client = await oauth.registered();

  for (const assertion of [
    hmacAssertion(client.client_id),
    unsignedAssertion(client.client_id),
    "not-a-jwt",
  ]) {
    const response = await oauth.token({
      grant_type: "refresh_token",
      refresh_token: "unused",
      client_id: client.client_id,
      client_assertion_type: JWT_BEARER,
      client_assertion: assertion,
    });
    expect(response.status()).toBe(401);
    expect(response.headers()["cache-control"]).toBe("no-store");
    await expectOAuthError(response, "invalid_client");
  }
  const mixed = await oauth.token({
    grant_type: "refresh_token",
    refresh_token: "unused",
    client_id: client.client_id,
    client_secret: "guess",
    client_assertion_type: JWT_BEARER,
    client_assertion: hmacAssertion(client.client_id),
  });
  await expectOAuthError(mixed, "invalid_request");
});

test("an admin scope ceiling caps the consent page and narrows the grants a client already holds", async ({
  request,
}) => {
  const oauth = new OAuthClient(request);
  const user = await signedUp(new BillingSession(request));
  const admin = await signupWithRole(request, "admin");
  const connection = await connectOverApi(oauth, user, WIDE_SCOPES);
  const listed = await adminClient(admin, connection.client.client_id);
  expect(listed.allowedScopes).toBeNull();

  const changed = await admin.json<{
    client: AdminClient;
    narrowedGrants: number;
    revokedGrants: number;
  }>(
    await admin.call("PUT", `/v1/admin/integrations/clients/${listed.id}/scopes`, {
      allowedScopes: ["catalog:read", "videos:read"],
      reason: "security suite ceiling",
    }),
    200,
  );
  expect(changed.client.allowedScopes).toEqual(["catalog:read", "videos:read"]);
  expect([changed.narrowedGrants, changed.revokedGrants]).toEqual([1, 0]);

  const refreshed = await oauth.refresh(
    connection.client.client_id,
    connection.tokens.refresh_token,
  );
  expect(refreshed.status(), await refreshed.text()).toBe(200);
  expect(((await refreshed.json()) as { scope: string }).scope).toBe("catalog:read videos:read");

  const location = await oauth.consentLocation(
    authorizationQuery({
      clientId: connection.client.client_id,
      scopes: WIDE_SCOPES,
      pkce: newPkce(),
      state: randomUUID(),
    }),
  );
  const consent = await readConsent(user, requestIdOf(location));
  expect(consent.scopes.map((scope) => scope.scope)).toEqual(["catalog:read", "videos:read"]);
  const beyond = await user.call("POST", `/v1/oauth/requests/${requestIdOf(location)}/approve`, {
    scopes: WIDE_SCOPES,
    dailyCreditLimit: 10,
  });
  expect(beyond.status()).toBe(422);
});

test("only integrations admins may change a scope ceiling", async ({ request }) => {
  const oauth = new OAuthClient(request);
  const user = await signedUp(new BillingSession(request));
  const client = await oauth.registered();
  const admin = await signupWithRole(request, "admin");
  const listed = await adminClient(admin, client.client_id);

  const refused = await user.call("PUT", `/v1/admin/integrations/clients/${listed.id}/scopes`, {
    allowedScopes: ["catalog:read"],
    reason: "not allowed",
  });

  expect(refused.status()).toBe(403);
});
