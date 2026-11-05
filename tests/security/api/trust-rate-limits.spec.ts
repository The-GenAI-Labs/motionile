import { randomBytes, randomUUID } from "node:crypto";

import { type APIResponse, expect, test } from "@playwright/test";

import { AuthApi } from "../../support/auth.js";
import { type Problem, PROBLEM_JSON } from "./support.js";

const CONTACT_PER_HOUR = 5;
const REPORTS_PER_HOUR = 10;

function shareSlug(): string {
  return randomBytes(12).toString("base64url");
}

async function expectRateLimited(response: APIResponse): Promise<void> {
  expect(response.status(), await response.text()).toBe(429);
  expect(response.headers()["content-type"]).toBe(PROBLEM_JSON);
  expect(((await response.json()) as Problem).code).toBe("rate_limited");
  expect(Number(response.headers()["retry-after"])).toBeGreaterThan(0);
}

test("the contact form accepts a few messages from one address and then refuses more", async ({
  request,
}) => {
  const visitor = new AuthApi(request);
  const message = (index: number): Record<string, unknown> => ({
    name: "Rate limit visitor",
    email: visitor.email,
    subject: `Question ${String(index)} ${randomUUID().slice(0, 8)}`,
    body: "How do credits work when a video fails?",
  });
  for (let index = 0; index < CONTACT_PER_HOUR; index += 1) {
    const accepted = await visitor.send("POST", "/v1/contact", message(index));
    expect(accepted.status(), await accepted.text()).toBe(202);
  }
  await expectRateLimited(await visitor.send("POST", "/v1/contact", message(CONTACT_PER_HOUR)));

  const elsewhere = new AuthApi(request);
  expect((await elsewhere.send("POST", "/v1/contact", message(0))).status()).toBe(202);
});

test("the contact form and reports refuse a missing or failed Turnstile proof", async ({
  request,
}) => {
  for (const token of ["", "fail"]) {
    const visitor = new AuthApi(request);
    const contact = await visitor.send(
      "POST",
      "/v1/contact",
      {
        name: "Turnstile visitor",
        email: visitor.email,
        subject: "Turnstile check",
        body: "This message has no valid proof.",
      },
      { "X-Turnstile-Token": token },
    );
    expect([400, 403], await contact.text()).toContain(contact.status());
    const report = await visitor.send(
      "POST",
      "/v1/reports",
      { shareSlug: shareSlug(), reason: "spam_or_scam" },
      { "X-Turnstile-Token": token },
    );
    expect([400, 403], await report.text()).toContain(report.status());
  }
});

test("signed-out reports from one address are limited per hour", async ({ request }) => {
  const reporter = new AuthApi(request);
  const report = (): Record<string, unknown> => ({
    shareSlug: shareSlug(),
    reason: "spam_or_scam",
    details: "Looks like a scam advert.",
  });
  for (let index = 0; index < REPORTS_PER_HOUR; index += 1) {
    const accepted = await reporter.send("POST", "/v1/reports", report());
    expect(accepted.status(), await accepted.text()).toBe(202);
    expect(await accepted.json()).toEqual({ status: "received" });
  }
  await expectRateLimited(await reporter.send("POST", "/v1/reports", report()));

  const elsewhere = new AuthApi(request);
  expect((await elsewhere.send("POST", "/v1/reports", report())).status()).toBe(202);
});
