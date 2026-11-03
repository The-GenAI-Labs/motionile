import { randomBytes } from "node:crypto";

import { type APIRequestContext, type APIResponse, expect, test } from "@playwright/test";

import {
  ALL_PLATFORMS,
  FACEBOOK_APP_SECRET,
  type PublishingUser,
  publishingUser,
  signedRequest,
  THREADS_APP_SECRET,
} from "../../support/publishing.js";
import { ALLOWED_ORIGIN, uniqueClientIp } from "./support.js";

const CONNECTIONS_PATH = "/settings/connections";
const META_USER = "meta-user-4242";
const THREADS_USER = "threads-user-4242";
const API_BASE_URL = process.env["API_BASE_URL"] ?? "http://localhost:8000";
const CALLBACK_ROOT = "/v1/publishing/callbacks";
const FORM = { "Content-Type": "application/x-www-form-urlencoded" };
const MAX_BODY_BYTES = 16384;

function code(label: string): string {
  return `${label}-${randomBytes(8).toString("hex")}`;
}

function outcomeOf(location: string): URLSearchParams {
  const url = new URL(location);
  expect(url.origin).toBe(ALLOWED_ORIGIN);
  expect(url.pathname).toBe(CONNECTIONS_PATH);
  return url.searchParams;
}

function locationOf(response: { status(): number; headers(): Record<string, string> }): string {
  expect(response.status()).toBe(302);
  return response.headers()["location"] ?? "";
}

test.describe.configure({ mode: "serial", timeout: 300000 });

test.describe("OAuth state", () => {
  let owner: PublishingUser;
  let other: PublishingUser;

  test.beforeAll(async ({ playwright }) => {
    owner = await publishingUser(await playwright.request.newContext(), ALL_PLATFORMS);
    other = await publishingUser(await playwright.request.newContext(), ALL_PLATFORMS);
  });

  test("starting a connection returns an authorization URL with a fresh single use state and PKCE", async () => {
    const first = await owner.api.authorizationOf("youtube");
    const second = await owner.api.authorizationOf("youtube");

    expect(first.state).not.toBe(second.state);
    expect(first.state.length).toBeGreaterThanOrEqual(32);
    expect(first.url.searchParams.get("code_challenge")).toBeTruthy();
    expect(new URL(first.redirectUri).pathname).toBe("/v1/publishing/oauth/youtube/callback");
  });

  test("a state is consumed by the first callback and a replay connects nothing more", async ({
    playwright,
  }) => {
    const user = await publishingUser(await playwright.request.newContext(), ["threads"]);
    const { state } = await user.api.authorizationOf("threads");

    const first = outcomeOf(
      locationOf(await user.api.callback("threads", { code: code("a"), state })),
    );
    const replay = outcomeOf(
      locationOf(await user.api.callback("threads", { code: code("b"), state })),
    );

    expect(first.get("result")).toBe("connected");
    expect(replay.get("result")).toBe("failed");
    expect(replay.get("code")).toBe("oauth_state_invalid");
    expect(await user.api.accounts()).toHaveLength(1);
  });

  test("another user's callback with a stolen state fails and burns the state for the victim too", async () => {
    const { state } = await owner.api.authorizationOf("x");

    const stolen = outcomeOf(
      locationOf(await other.api.callback("x", { code: code("evil"), state })),
    );
    const victim = outcomeOf(
      locationOf(await owner.api.callback("x", { code: code("honest"), state })),
    );

    expect(stolen.get("result")).toBe("failed");
    expect(stolen.get("code")).toBe("oauth_state_invalid");
    expect(victim.get("result")).toBe("failed");
    expect(await other.api.accounts()).toEqual([]);
    expect((await owner.api.accounts()).filter((account) => account.platform === "x")).toEqual([]);
  });

  test("a state started for one platform cannot complete another platform's connection", async () => {
    const { state } = await owner.api.authorizationOf("linkedin");

    const crossed = outcomeOf(
      locationOf(await owner.api.callback("tiktok", { code: code("c"), state })),
    );

    expect(crossed.get("result")).toBe("failed");
    expect(crossed.get("code")).toBe("oauth_state_invalid");
    expect((await owner.api.accounts()).filter((account) => account.platform === "tiktok")).toEqual(
      [],
    );
  });

  test("an invented, empty, truncated or oversized state is rejected without a connection", async ({
    playwright,
  }) => {
    const owner = await publishingUser(await playwright.request.newContext(), ["blogger"]);
    const real = await owner.api.authorizationOf("blogger");
    const states = [
      code("invented"),
      "",
      real.state.slice(0, -4),
      `${real.state}00`,
      "x".repeat(5000),
    ];

    for (const state of states) {
      const response = await owner.api.callback("blogger", { code: code("d"), state });
      expect([302, 422]).toContain(response.status());
      if (response.status() === 302) {
        const parameters = outcomeOf(locationOf(response));
        expect(parameters.get("result")).toBe("failed");
      }
    }
    expect(
      (await owner.api.accounts()).filter((account) => account.platform === "blogger"),
    ).toEqual([]);
  });

  test("a callback without a code or state fails with oauth_callback_invalid and one with an error is denied", async ({
    playwright,
  }) => {
    const owner = await publishingUser(await playwright.request.newContext(), ["instagram"]);
    const { state } = await owner.api.authorizationOf("instagram");

    const noCode = outcomeOf(locationOf(await owner.api.callback("instagram", { state })));
    const noState = outcomeOf(
      locationOf(await owner.api.callback("instagram", { code: code("e") })),
    );
    const denied = outcomeOf(
      locationOf(await owner.api.callback("instagram", { error: "access_denied", state })),
    );

    expect([noCode.get("result"), noCode.get("code")]).toEqual([
      "failed",
      "oauth_callback_invalid",
    ]);
    expect([noState.get("result"), noState.get("code")]).toEqual([
      "failed",
      "oauth_callback_invalid",
    ]);
    expect(denied.get("result")).toBe("denied");
  });

  test("a platform that denies the code leaves nothing connected", async () => {
    const { state } = await owner.api.authorizationOf("facebook");

    const rejected = outcomeOf(
      locationOf(await owner.api.callback("facebook", { code: "denied", state })),
    );

    expect(rejected.get("result")).toBe("failed");
    expect(rejected.get("code")).toBe("authorization_denied");
    expect(
      (await owner.api.accounts()).filter((account) => account.platform === "facebook"),
    ).toEqual([]);
  });

  test("a callback without a session redirects to the connections page with unauthenticated and nothing else", async ({
    playwright,
  }) => {
    const anonymous = await playwright.request.newContext({
      extraHTTPHeaders: { "X-Forwarded-For": uniqueClientIp() },
    });
    const response = await anonymous.get(
      `${API_BASE_URL}/v1/publishing/oauth/youtube/callback?code=${code("f")}&state=${code("g")}`,
      { maxRedirects: 0 },
    );
    const parameters = outcomeOf(locationOf(response));

    expect(parameters.get("result")).toBe("failed");
    expect(parameters.get("code")).toBe("unauthenticated");
  });

  test("the callback redirect always points at the configured web origin whatever the request claims", async ({
    playwright,
  }) => {
    const owner = await publishingUser(await playwright.request.newContext(), ["youtube"]);
    const { state } = await owner.api.authorizationOf("youtube");
    const response = await owner.creator.session.auth.send(
      "GET",
      `/v1/publishing/oauth/youtube/callback?code=${code("h")}&state=${state}&redirect=https://evil.example/&next=//evil.example`,
      undefined,
      { Origin: "https://evil.example" },
    );

    const location = locationOf(response);

    expect(new URL(location).origin).toBe(ALLOWED_ORIGIN);
    expect(location).not.toContain("evil.example");
  });

  test("starting OAuth needs the CSRF token and an allowed origin", async () => {
    const withoutToken = await owner.creator.session.auth.send(
      "POST",
      "/v1/publishing/oauth/youtube/start",
      { variant: "default" },
      { "X-CSRF-Token": "" },
    );
    const foreignOrigin = await owner.creator.session.auth.send(
      "POST",
      "/v1/publishing/oauth/youtube/start",
      { variant: "default" },
      { Origin: "https://evil.example" },
    );

    expect(withoutToken.status()).toBe(403);
    expect(foreignOrigin.status()).toBe(403);
  });

  test("an unknown variant or a key platform cannot start OAuth", async ({ playwright }) => {
    const fresh = await publishingUser(await playwright.request.newContext(), ["youtube", "devto"]);
    const unknownVariant = await fresh.api.startOAuth("youtube", "admin");
    const keyPlatform = await fresh.api.startOAuth("devto");
    const badPlatform = await fresh.creator.call("POST", "/v1/publishing/oauth/myspace/start", {
      variant: "default",
    });

    expect(unknownVariant.status()).toBe(422);
    expect(keyPlatform.status()).toBe(422);
    expect(badPlatform.status()).toBe(422);
  });
});

test.describe("platform callbacks", () => {
  let owner: PublishingUser;
  let accountIds: { meta: string; threads: string };

  async function post(
    path: string,
    body: string,
    request: APIRequestContext,
  ): Promise<APIResponse> {
    return request.post(`${API_BASE_URL}${CALLBACK_ROOT}${path}`, {
      headers: FORM,
      data: body,
      maxRedirects: 0,
    });
  }

  test.beforeAll(async ({ playwright }) => {
    owner = await publishingUser(await playwright.request.newContext(), ["facebook", "threads"]);
    const meta = await owner.api.seedAccount("facebook", { providerUserId: META_USER });
    const threads = await owner.api.seedAccount("threads", { providerUserId: THREADS_USER });
    accountIds = { meta: meta.id, threads: threads.id };
  });

  const invalid: [string, (secret: string) => string][] = [
    [
      "a signature made with another secret",
      () => `signed_request=${signedRequest("another-secret", { user_id: META_USER })}`,
    ],
    [
      "a payload altered after signing",
      (secret) => {
        const [signature] = signedRequest(secret, { user_id: META_USER }).split(".");
        const altered = Buffer.from(
          JSON.stringify({
            algorithm: "HMAC-SHA256",
            user_id: "someone-else",
            issued_at: Math.floor(Date.now() / 1000),
          }),
        ).toString("base64url");
        return `signed_request=${signature ?? ""}.${altered}`;
      },
    ],
    [
      "a signature cut off",
      (secret) => `signed_request=${signedRequest(secret, { user_id: META_USER }).slice(1)}`,
    ],
    ["no dot between signature and payload", () => "signed_request=abcdef"],
    ["an empty value", () => "signed_request="],
    [
      "a payload that is not JSON",
      () =>
        `signed_request=${Buffer.from("x").toString("base64url")}.${Buffer.from("not json").toString("base64url")}`,
    ],
    [
      "an algorithm other than HMAC-SHA256",
      (secret) =>
        `signed_request=${signedRequest(secret, { user_id: META_USER, algorithm: "none" })}`,
    ],
    [
      "a request issued far in the past",
      (secret) =>
        `signed_request=${signedRequest(secret, { user_id: META_USER, issued_at: 1_000_000_000 })}`,
    ],
    [
      "a request issued in the future",
      (secret) =>
        `signed_request=${signedRequest(secret, { user_id: META_USER, issued_at: Math.floor(Date.now() / 1000) + 86_400 })}`,
    ],
    [
      "a user id with path characters",
      (secret) => `signed_request=${signedRequest(secret, { user_id: "../admin" })}`,
    ],
  ];

  const routes: [string, string, string][] = [
    ["Meta deauthorization", "/meta/deauthorize", FACEBOOK_APP_SECRET],
    ["Meta data deletion", "/meta/data-deletion", FACEBOOK_APP_SECRET],
    ["Threads uninstall", "/threads/uninstall", THREADS_APP_SECRET],
    ["Threads delete", "/threads/delete", THREADS_APP_SECRET],
  ];

  for (const [routeLabel, path, secret] of routes) {
    for (const [label, build] of invalid) {
      test(`${routeLabel} refuses ${label}`, async ({ playwright }) => {
        const request = await playwright.request.newContext();

        const response = await post(path, build(secret), request);

        expect([400, 401], await response.text()).toContain(response.status());
        const problem = (await response.json()) as { code: string };
        expect(problem.code).toMatch(/^signed_request_(invalid|missing)$/);
      });
    }
  }

  test("the Meta secret does not validate a Threads callback and the Threads secret does not validate Meta's", async ({
    playwright,
  }) => {
    const request = await playwright.request.newContext();

    const metaWithThreads = await post(
      "/meta/deauthorize",
      `signed_request=${signedRequest(THREADS_APP_SECRET, { user_id: META_USER })}`,
      request,
    );
    const threadsWithMeta = await post(
      "/threads/uninstall",
      `signed_request=${signedRequest(FACEBOOK_APP_SECRET, { user_id: THREADS_USER })}`,
      request,
    );

    expect(metaWithThreads.status()).toBe(401);
    expect(threadsWithMeta.status()).toBe(401);
  });

  test("a body without the field, with it twice or far too large is refused", async ({
    playwright,
  }) => {
    const request = await playwright.request.newContext();
    const valid = signedRequest(FACEBOOK_APP_SECRET, { user_id: META_USER });

    const missing = await post("/meta/deauthorize", "other=1", request);
    const twice = await post(
      "/meta/deauthorize",
      `signed_request=${valid}&signed_request=${valid}`,
      request,
    );
    const huge = await post(
      "/meta/deauthorize",
      `signed_request=${"a".repeat(MAX_BODY_BYTES * 2)}`,
      request,
    );

    expect(missing.status()).toBe(400);
    expect(twice.status()).toBe(400);
    expect(huge.status()).toBe(413);
  });

  test("none of the refused callbacks touched a connected account", async () => {
    const accounts = await owner.api.accounts();

    expect(accounts.map((account) => account.status)).toEqual(["active", "active"]);
    expect(await owner.api.credentialsStored(accountIds.meta)).toBe(true);
    expect(await owner.api.credentialsStored(accountIds.threads)).toBe(true);
  });

  test("an unknown deletion confirmation code is not found and codes cannot be enumerated by shape", async ({
    playwright,
  }) => {
    const request = await playwright.request.newContext();

    const unknown = await request.get(
      `${API_BASE_URL}${CALLBACK_ROOT}/data-deletion/${"a".repeat(32)}`,
    );
    const malformed = await request.get(`${API_BASE_URL}${CALLBACK_ROOT}/data-deletion/x`);
    const traversal = await request.get(
      `${API_BASE_URL}${CALLBACK_ROOT}/data-deletion/..%2f..%2fadmin`,
    );

    expect(unknown.status()).toBe(404);
    expect([404, 422]).toContain(malformed.status());
    expect([404, 422]).toContain(traversal.status());
  });

  test("a correctly signed Meta deauthorization revokes the matching account and only that one", async ({
    playwright,
  }) => {
    const request = await playwright.request.newContext();

    const response = await post(
      "/meta/deauthorize",
      `signed_request=${signedRequest(FACEBOOK_APP_SECRET, { user_id: META_USER })}`,
      request,
    );

    expect(response.status(), await response.text()).toBe(200);
    const accounts = await owner.api.accounts(true);
    expect(accounts.find((account) => account.id === accountIds.meta)?.status).not.toBe("active");
    expect(accounts.find((account) => account.id === accountIds.threads)?.status).toBe("active");
    expect(await owner.api.credentialsStored(accountIds.threads)).toBe(true);
  });

  test("a correctly signed Threads delete request erases the account and gives a status page code", async ({
    playwright,
  }) => {
    const request = await playwright.request.newContext();

    const response = await post(
      "/threads/delete",
      `signed_request=${signedRequest(THREADS_APP_SECRET, { user_id: THREADS_USER })}`,
      request,
    );

    expect(response.status(), await response.text()).toBe(200);
    const receipt = (await response.json()) as { url: string; confirmation_code: string };
    expect(receipt.confirmation_code).toMatch(/^[A-Za-z0-9_-]{6,128}$/);
    expect(new URL(receipt.url).pathname).toContain("/legal/data-deletion");
    const status = await request.get(
      `${API_BASE_URL}${CALLBACK_ROOT}/data-deletion/${receipt.confirmation_code}`,
    );
    expect(status.status()).toBe(200);
    expect(((await status.json()) as { status: string }).status).toBe("completed");
    expect(JSON.stringify(await owner.api.accounts())).not.toContain(accountIds.threads);
  });
});

test.describe("disconnecting", () => {
  test("deletes the stored credentials, keeps the history row and cannot be used to publish", async ({
    playwright,
  }) => {
    const user = await publishingUser(await playwright.request.newContext(), ["youtube", "devto"]);
    const account = await user.api.seedAccount("youtube", { handle: "@leaving" });
    expect(await user.api.credentialsStored(account.id)).toBe(true);

    const removed = await user.creator.call("DELETE", `/v1/publishing/accounts/${account.id}`);

    expect(removed.status()).toBe(204);
    expect((await user.api.accounts()).map((item) => item.id)).not.toContain(account.id);
    const history = (await user.api.accounts(true)).find((item) => item.id === account.id);
    expect(history?.status).toBe("disconnected");
    const jobId = await user.api.seedJob(["16:9"]);
    const draft = await user.api.createPublication(jobId, [
      {
        accountId: account.id,
        title: "Gone",
        caption: "Gone",
        settings: { privacy_status: "private", made_for_kids: false, category_id: "27" },
      },
    ]);
    expect([404, 409, 422]).toContain(draft.status());
    const again = await user.creator.call("DELETE", `/v1/publishing/accounts/${account.id}`);
    expect([204, 404]).toContain(again.status());
  });

  test("a disconnected account's credentials are gone for the test read as well", async ({
    playwright,
  }) => {
    const user = await publishingUser(await playwright.request.newContext(), ["devto"]);
    const account = await user.api.seedAccount("devto");
    await user.creator.call("DELETE", `/v1/publishing/accounts/${account.id}`);

    expect(await user.api.credentialsStored(account.id)).toBe(false);
  });

  test("validating a disconnected account answers conflict or not found, never a refreshed token", async ({
    playwright,
  }) => {
    const user = await publishingUser(await playwright.request.newContext(), ["x"]);
    const account = await user.api.seedAccount("x");
    await user.creator.call("DELETE", `/v1/publishing/accounts/${account.id}`);

    const validated = await user.creator.call(
      "POST",
      `/v1/publishing/accounts/${account.id}/validate`,
    );

    expect([404, 409]).toContain(validated.status());
    expect((await validated.text()).toLowerCase()).not.toContain("fake-access");
  });
});
