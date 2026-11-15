import { Buffer } from "node:buffer";

import { type APIRequestContext, expect, test } from "@playwright/test";

import { BillingSession, expectProblem } from "../../support/billing.js";
import { part, PNG_TYPE, scenePng } from "../../support/upload-samples.js";

const AVATAR = "/v1/users/me/avatar";
const ONBOARDING = "/v1/users/me/preferences/onboarding";
const MEBIBYTE = 1024 * 1024;
const OVER_DEFAULT_AVATAR_LIMIT = 3 * MEBIBYTE;
const API_BASE_URL = process.env["API_BASE_URL"] ?? "http://localhost:8000";

let request: APIRequestContext;
let owner: BillingSession;
let neighbour: BillingSession;

test.describe.configure({ mode: "serial", timeout: 120000 });

test.beforeAll(async ({ playwright }) => {
  request = await playwright.request.newContext();
  owner = new BillingSession(request);
  neighbour = new BillingSession(request);
  await Promise.all([owner.signup(), neighbour.signup()]);
});

test.afterAll(async () => {
  await request.dispose();
});

test("a normal avatar is accepted through the bounded reader", async () => {
  const response = await owner.auth.sendMultipart("PUT", AVATAR, {
    file: part("avatar.png", PNG_TYPE, scenePng()),
  });

  expect(response.status(), await response.text()).toBe(200);
});

test("an avatar above the configured cap is refused with avatar_too_large", async () => {
  const oversized = Buffer.concat([scenePng(), Buffer.alloc(OVER_DEFAULT_AVATAR_LIMIT, 0x41)]);

  const response = await owner.auth.sendMultipart("PUT", AVATAR, {
    file: part("avatar.png", PNG_TYPE, oversized),
  });

  await expectProblem(response, 413, "avatar_too_large");
});

test("an extra multipart part next to the avatar is refused", async () => {
  const response = await owner.auth.sendMultipart("PUT", AVATAR, {
    file: part("avatar.png", PNG_TYPE, scenePng()),
    owner: part("owner.txt", "text/plain", Buffer.from("someone-else")),
  });

  await expectProblem(response, 422, "validation_failed");
});

test("a body that is not multipart is refused", async () => {
  const response = await owner.auth.send("PUT", AVATAR, { file: "not an image" });

  expect(response.status()).toBe(422);
});

test("an anonymous upload is refused before its body is read", async () => {
  const response = await request.fetch(new URL(AVATAR, API_BASE_URL).toString(), {
    method: "PUT",
    multipart: {
      file: part("avatar.png", PNG_TYPE, Buffer.alloc(OVER_DEFAULT_AVATAR_LIMIT, 0x41)),
    },
    maxRedirects: 0,
  });

  expect([401, 403]).toContain(response.status());
  const body = await response.text();
  expect(body).not.toContain("avatar_too_large");
});

test("the tour state of one account is never visible to another", async () => {
  const dismissed = await owner.call("PATCH", ONBOARDING, { tourDismissed: true });
  expect(dismissed.status(), await dismissed.text()).toBe(200);

  const theirs = await neighbour.call("GET", ONBOARDING);

  expect(theirs.status()).toBe(200);
  expect(await theirs.json()).toEqual({
    tourStarted: false,
    tourDismissed: false,
    welcomeDismissedFor: null,
  });
});

test("the tour cannot be moved backwards or given unknown fields", async () => {
  for (const body of [{ tourDismissed: false }, { tourStarted: true, userId: "x" }, {}]) {
    const response = await owner.call("PATCH", ONBOARDING, body);

    expect(response.status(), JSON.stringify(body)).toBe(422);
  }
});
