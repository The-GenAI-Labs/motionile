import { createHash, randomBytes, randomUUID } from "node:crypto";

import { type APIRequestContext, type APIResponse, expect } from "@playwright/test";

import { uniqueClientIp } from "../security/api/support.js";
import type { BillingSession } from "./billing.js";
import { MCP_RESOURCE_URL } from "./mcp.js";

export const OAUTH_API_ORIGIN = process.env["API_BASE_URL"] ?? "http://localhost:8000";
export const LOOPBACK_REDIRECT_URI = "http://127.0.0.1/callback";
export const REGISTRATIONS_PER_IP_PER_HOUR = 20;

export interface Pkce {
  verifier: string;
  challenge: string;
}

export interface RegisteredClient {
  client_id: string;
  client_name: string;
  redirect_uris: string[];
  token_endpoint_auth_method: string;
}

export interface TokenSet {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  scope: string;
  token_type: string;
}

export interface OAuthError {
  error: string;
  error_description?: string;
}

export interface ConsentScope {
  scope: string;
  label: string;
  preselected: boolean;
}

export interface ConsentRequest {
  requestId: string;
  client: { name: string; clientId: string; redirectUri: string; verified: boolean };
  scopes: ConsentScope[];
  dailyCreditLimit: { default: number; maximum: number };
}

export interface AuthorizationRequest {
  clientId: string;
  scopes: readonly string[];
  pkce: Pkce;
  state: string;
  redirectUri?: string;
}

export interface Connection {
  client: RegisteredClient;
  tokens: TokenSet;
  pkce: Pkce;
}

export function newPkce(): Pkce {
  const verifier = randomBytes(32).toString("base64url");
  return { verifier, challenge: createHash("sha256").update(verifier).digest("base64url") };
}

export function authorizationQuery(request: AuthorizationRequest): Record<string, string> {
  return {
    client_id: request.clientId,
    redirect_uri: request.redirectUri ?? LOOPBACK_REDIRECT_URI,
    response_type: "code",
    code_challenge: request.pkce.challenge,
    code_challenge_method: "S256",
    resource: MCP_RESOURCE_URL,
    scope: request.scopes.join(" "),
    state: request.state,
  };
}

export function requestIdOf(location: string): string {
  const id = new URL(location, OAUTH_API_ORIGIN).searchParams.get("request");
  if (id === null) throw new Error(`${location} is not a consent page address`);
  return id;
}

export function queryOf(location: string): URLSearchParams {
  return new URL(location, OAUTH_API_ORIGIN).searchParams;
}

export class OAuthClient {
  readonly ip = uniqueClientIp();

  constructor(
    private readonly request: APIRequestContext,
    readonly baseUrl: string = OAUTH_API_ORIGIN,
  ) {}

  private url(path: string): string {
    return new URL(path, this.baseUrl).toString();
  }

  async metadata(): Promise<Record<string, unknown>> {
    const response = await this.request.get(this.url("/.well-known/oauth-authorization-server"), {
      headers: { "X-Forwarded-For": this.ip },
    });
    expect(response.status(), await response.text()).toBe(200);
    return (await response.json()) as Record<string, unknown>;
  }

  async register(
    name = `Test assistant ${randomUUID().slice(0, 8)}`,
    redirectUris: readonly string[] = [LOOPBACK_REDIRECT_URI],
  ): Promise<APIResponse> {
    return this.request.post(this.url("/v1/oauth/register"), {
      headers: { "X-Forwarded-For": this.ip },
      data: {
        client_name: name,
        redirect_uris: [...redirectUris],
        token_endpoint_auth_method: "none",
        grant_types: ["authorization_code", "refresh_token"],
      },
    });
  }

  async registered(
    name?: string,
    redirectUris: readonly string[] = [LOOPBACK_REDIRECT_URI],
  ): Promise<RegisteredClient> {
    const response = await this.register(name, redirectUris);
    expect(response.status(), await response.text()).toBe(201);
    return (await response.json()) as RegisteredClient;
  }

  async authorize(query: Record<string, string>): Promise<APIResponse> {
    return this.request.get(this.url("/v1/oauth/authorize"), {
      headers: { "X-Forwarded-For": this.ip },
      params: query,
      maxRedirects: 0,
    });
  }

  async consentLocation(query: Record<string, string>): Promise<string> {
    const response = await this.authorize(query);
    expect(response.status(), await response.text()).toBe(302);
    const location = response.headers()["location"] ?? "";
    expect(new URL(location, this.baseUrl).pathname).toBe("/oauth/consent");
    return location;
  }

  async token(form: Record<string, string>): Promise<APIResponse> {
    return this.request.post(this.url("/v1/oauth/token"), {
      headers: { "X-Forwarded-For": this.ip },
      form,
    });
  }

  async exchangeRequest(
    clientId: string,
    code: string,
    pkce: Pkce,
    redirectUri: string = LOOPBACK_REDIRECT_URI,
  ): Promise<APIResponse> {
    return this.token({
      grant_type: "authorization_code",
      code,
      redirect_uri: redirectUri,
      code_verifier: pkce.verifier,
      resource: MCP_RESOURCE_URL,
      client_id: clientId,
    });
  }

  async exchange(
    clientId: string,
    code: string,
    pkce: Pkce,
    redirectUri: string = LOOPBACK_REDIRECT_URI,
  ): Promise<TokenSet> {
    const response = await this.exchangeRequest(clientId, code, pkce, redirectUri);
    expect(response.status(), await response.text()).toBe(200);
    return (await response.json()) as TokenSet;
  }

  async refresh(clientId: string, refreshToken: string): Promise<APIResponse> {
    return this.token({
      grant_type: "refresh_token",
      refresh_token: refreshToken,
      resource: MCP_RESOURCE_URL,
      client_id: clientId,
    });
  }

  async revoke(clientId: string, token: string): Promise<APIResponse> {
    return this.request.post(this.url("/v1/oauth/revoke"), {
      headers: { "X-Forwarded-For": this.ip },
      form: { token, client_id: clientId },
    });
  }
}

export async function expectOAuthError(response: APIResponse, error: string): Promise<void> {
  const text = await response.text();
  expect(response.status(), text).toBeGreaterThanOrEqual(400);
  expect((JSON.parse(text) as OAuthError).error, text).toBe(error);
}

export async function readConsent(
  session: BillingSession,
  requestId: string,
): Promise<ConsentRequest> {
  return session.json<ConsentRequest>(
    await session.call("GET", `/v1/oauth/requests/${requestId}`),
    200,
  );
}

export async function approveConsent(
  session: BillingSession,
  requestId: string,
  scopes: readonly string[],
  dailyCreditLimit: number,
): Promise<URLSearchParams> {
  await readConsent(session, requestId);
  const approved = await session.json<{ redirectUrl: string }>(
    await session.call("POST", `/v1/oauth/requests/${requestId}/approve`, {
      scopes: [...scopes],
      dailyCreditLimit,
    }),
    200,
  );
  return new URL(approved.redirectUrl).searchParams;
}

export async function connectOverApi(
  oauth: OAuthClient,
  session: BillingSession,
  scopes: readonly string[],
  dailyCreditLimit = 100,
): Promise<Connection> {
  const client = await oauth.registered();
  const pkce = newPkce();
  const state = randomUUID();
  const location = await oauth.consentLocation(
    authorizationQuery({ clientId: client.client_id, scopes, pkce, state }),
  );
  const redirect = await approveConsent(session, requestIdOf(location), scopes, dailyCreditLimit);
  expect(redirect.get("state")).toBe(state);
  const code = redirect.get("code");
  if (code === null) throw new Error("The approval did not return a code");
  return { client, pkce, tokens: await oauth.exchange(client.client_id, code, pkce) };
}

export interface CreatedApiKey {
  apiKey: { id: string; name: string; prefix: string; scopes: string[] };
  key: string;
}

export async function createApiKey(
  session: BillingSession,
  scopes: readonly string[],
  name = `Key ${randomUUID().slice(0, 8)}`,
): Promise<CreatedApiKey> {
  return session.json<CreatedApiKey>(
    await session.call("POST", "/v1/integrations/api-keys", { name, scopes: [...scopes] }),
    201,
  );
}

export async function revokeApiKey(session: BillingSession, id: string): Promise<void> {
  const response = await session.call("DELETE", `/v1/integrations/api-keys/${id}`);
  expect(response.status(), await response.text()).toBe(204);
}
