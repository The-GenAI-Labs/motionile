import { type APIRequestContext, expect, test } from "@playwright/test";

import { AuthApi } from "../../support/auth.js";
import { BillingSession } from "../../support/billing.js";
import { challengeOf, MCP_RESOURCE_URL, MCP_URL, McpClient } from "../../support/mcp.js";
import { connectOverApi, createApiKey, OAuthClient } from "../../support/mcp-oauth.js";

const ACCESS_COOKIE = "__Secure-mo_at";
const REFRESH_COOKIE = "__Secure-mo_rt";
const PROTECTED_RESOURCE_PATH = "/.well-known/oauth-protected-resource";

function metadataUrlFor(resource: string): string {
  const parts = new URL(resource);
  return `${parts.origin}${PROTECTED_RESOURCE_PATH}${parts.pathname}`;
}

function encode(value: Record<string, unknown>): string {
  return Buffer.from(JSON.stringify(value)).toString("base64url");
}

async function apiStatusWith(request: APIRequestContext, token: string): Promise<number[]> {
  const asCookie = new AuthApi(request);
  asCookie.cookies.set(ACCESS_COOKIE, token);
  const asBearer = new AuthApi(request);
  return [
    (await asCookie.send("GET", "/v1/auth/me")).status(),
    (await asCookie.send("GET", "/v1/jobs")).status(),
    (
      await asBearer.send("GET", "/v1/auth/me", undefined, { Authorization: `Bearer ${token}` })
    ).status(),
  ];
}

test("an unauthenticated MCP request is challenged with the protected resource metadata", async ({
  request,
}) => {
  const anonymous = new McpClient(request, "");
  const exchange = await anonymous.send("tools/list");
  const challenge = challengeOf(exchange.headers);

  expect(exchange.status).toBe(401);
  expect(challenge.error).toBe("invalid_token");
  expect(challenge.resourceMetadata).toBe(metadataUrlFor(MCP_RESOURCE_URL));

  const issuer = (await new OAuthClient(request).metadata())["issuer"];
  const metadata = await request.get(
    new URL(`${PROTECTED_RESOURCE_PATH}${new URL(MCP_URL).pathname}`, MCP_URL).toString(),
  );
  expect(metadata.status()).toBe(200);
  expect(await metadata.json()).toMatchObject({
    resource: MCP_RESOURCE_URL,
    authorization_servers: [issuer],
    bearer_methods_supported: ["header"],
  });
});

test("an MCP access token is refused by the API", async ({ request }) => {
  const session = new BillingSession(request);
  await session.signup();
  const { tokens } = await connectOverApi(new OAuthClient(request), session, [
    "catalog:read",
    "videos:read",
  ]);
  expect((await new McpClient(request, tokens.access_token).send("tools/list")).status).toBe(200);

  expect(await apiStatusWith(request, tokens.access_token)).toEqual([401, 401, 401]);
  expect(await apiStatusWith(request, tokens.refresh_token)).toEqual([401, 401, 401]);
});

test("an API session token is refused by MCP", async ({ request }) => {
  const session = new BillingSession(request);
  await session.signup();
  const access = session.auth.cookies.get(ACCESS_COOKIE) ?? "";
  const refresh = session.auth.cookies.get(REFRESH_COOKIE) ?? "";
  expect(access.split(".")).toHaveLength(3);

  for (const token of [access, refresh]) {
    const exchange = await new McpClient(request, token).send("tools/list");
    expect(exchange.status).toBe(401);
    expect(challengeOf(exchange.headers).error).toBe("invalid_token");
  }
  expect((await session.call("GET", "/v1/auth/me")).status()).toBe(200);
});

test("an API key is accepted by MCP and refused by the API", async ({ request }) => {
  const session = new BillingSession(request);
  await session.signup();
  const { key } = await createApiKey(session, ["catalog:read"]);

  expect((await new McpClient(request, key).send("tools/list")).status).toBe(200);
  expect(await apiStatusWith(request, key)).toEqual([401, 401, 401]);
});

test("an MCP token re-signed claims or a changed audience is refused by MCP", async ({
  request,
}) => {
  const session = new BillingSession(request);
  await session.signup();
  const { tokens } = await connectOverApi(new OAuthClient(request), session, ["catalog:read"]);
  const [header = "", payload = "", signature = ""] = tokens.access_token.split(".");
  const claims = JSON.parse(Buffer.from(payload, "base64url").toString()) as Record<
    string,
    unknown
  >;
  expect([claims["aud"]].flat()).toContain(MCP_RESOURCE_URL);

  const variants = [
    `${header}.${encode({ ...claims, aud: "https://api.motionile.test" })}.${signature}`,
    `${header}.${encode({ ...claims, scope: "catalog:read videos:manage" })}.${signature}`,
    `${header}.${encode({ ...claims, exp: 1 })}.${signature}`,
    `${encode({ alg: "none", typ: "at+jwt" })}.${payload}.`,
    `${header}.${payload}.AAAAAAAA`,
  ];
  for (const token of variants) {
    expect((await new McpClient(request, token).send("tools/list")).status).toBe(401);
  }
  expect((await new McpClient(request, tokens.access_token).send("tools/list")).status).toBe(200);
});
