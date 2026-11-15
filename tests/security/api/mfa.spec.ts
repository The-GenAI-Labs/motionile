import { expect, test } from "@playwright/test";

import { signupWithRoleWithoutMfa } from "../../support/admin.js";
import { AuthApi } from "../../support/auth.js";
import {
  challenged,
  enrol,
  type Enrolment,
  MFA_COOKIE,
  signOut,
  totpCode,
  wrongCode,
} from "../../support/mfa.js";
import { FOREIGN_ORIGIN, type Problem, PROBLEM_JSON } from "./support.js";

const USER_FAILURE_LIMIT = 10;
const TICKET_ATTEMPTS = 5;
const LOCKOUT_WINDOW_SECONDS = 3600;

async function enrolledAndSignedOut(api: AuthApi): Promise<Enrolment> {
  await api.signup();
  const enrolment = await enrol(api);
  await signOut(api);
  return enrolment;
}

test("the MFA ticket cookie has its required security attributes", async ({ request }) => {
  const api = new AuthApi(request);
  await enrolledAndSignedOut(api);

  const login = await challenged(api);

  const cookies = login
    .headersArray()
    .filter((header) => header.name.toLowerCase() === "set-cookie")
    .map((header) => header.value);
  const ticket = cookies.find((value) => value.startsWith(MFA_COOKIE + "=")) ?? "";
  expect(ticket).toMatch(/HttpOnly/i);
  expect(ticket).toMatch(/Secure/i);
  expect(ticket).toMatch(/SameSite=Strict/i);
  expect(ticket).toContain("Path=/v1/auth");
  expect(ticket).toContain("Max-Age=300");
  expect(ticket).not.toMatch(/Domain=/i);
  const issued = cookies.filter((value) => !/Max-Age=0(?:;|$)/i.test(value));
  expect(issued.some((value) => value.startsWith("__Secure-mo_at="))).toBe(false);
  expect(issued.some((value) => value.startsWith("__Secure-mo_rt="))).toBe(false);
});

test("MFA verification refuses a foreign Origin before the code is checked", async ({
  request,
}) => {
  const api = new AuthApi(request);
  const enrolment = await enrolledAndSignedOut(api);
  await challenged(api);

  for (const origin of [FOREIGN_ORIGIN, "null"]) {
    const response = await api.send(
      "POST",
      "/v1/auth/mfa/verify",
      { code: totpCode(enrolment.secret) },
      { Origin: origin },
    );
    const problem = (await response.json()) as Problem;

    expect(response.status()).toBe(403);
    expect(response.headers()["content-type"]).toBe(PROBLEM_JSON);
    expect(["origin_forbidden", "origin_not_allowed"]).toContain(problem.code);
    expect(api.cookies.has("__Secure-mo_at")).toBe(false);
  }
  const allowed = await api.send("POST", "/v1/auth/mfa/verify", {
    code: wrongCode(enrolment.secret),
  });
  expect(allowed.status()).toBe(401);
  expect(((await allowed.json()) as Problem).code).toBe("invalid_mfa_code");
});

test("an admin MFA reset needs a session that passed the second factor", async ({ request }) => {
  const target = new AuthApi(request);
  const user = await target.signup();
  const admin = await signupWithRoleWithoutMfa(request, "admin");

  const response = await admin.call("POST", "/v1/admin/users/" + user.id + "/mfa/reset", {
    reason: "Lost the phone; identity checked by support",
  });
  const problem = (await response.json()) as Problem;

  expect(response.status()).toBe(403);
  expect(response.headers()["content-type"]).toBe(PROBLEM_JSON);
  expect(problem.code).toBe("mfa_enrollment_required");

  await enrol(admin.auth);
  const verified = await admin.call("POST", "/v1/admin/users/" + user.id + "/mfa/reset", {
    reason: "Lost the phone; identity checked by support",
  });
  expect(verified.status()).toBe(409);
  expect(((await verified.json()) as Problem).code).toBe("mfa_not_enrolled");
});

test("ten wrong codes across tickets lock verification with rate-limit headers", async ({
  request,
}) => {
  const api = new AuthApi(request);
  const enrolment = await enrolledAndSignedOut(api);
  const codes: string[] = [];
  for (let ticket = 0; ticket < USER_FAILURE_LIMIT / TICKET_ATTEMPTS; ticket += 1) {
    await challenged(api);
    for (let attempt = 0; attempt < TICKET_ATTEMPTS; attempt += 1) {
      const response = await api.send("POST", "/v1/auth/mfa/verify", {
        code: wrongCode(enrolment.secret),
      });
      expect(response.status()).toBe(401);
      codes.push(((await response.json()) as Problem).code);
    }
  }
  expect(codes.filter((code) => code === "invalid_challenge")).toHaveLength(
    USER_FAILURE_LIMIT / TICKET_ATTEMPTS,
  );
  await challenged(api);

  const limited = await api.send("POST", "/v1/auth/mfa/verify", {
    code: totpCode(enrolment.secret),
  });
  const problem = (await limited.json()) as Problem;
  const headers = limited.headers();

  expect(limited.status()).toBe(429);
  expect(headers["content-type"]).toBe(PROBLEM_JSON);
  expect(problem.code).toBe("rate_limited");
  expect(headers["ratelimit-limit"]).toBe(String(USER_FAILURE_LIMIT));
  expect(headers["ratelimit-remaining"]).toBe("0");
  expect(Number(headers["retry-after"])).toBeGreaterThanOrEqual(1);
  expect(Number(headers["retry-after"])).toBeLessThanOrEqual(LOCKOUT_WINDOW_SECONDS);
  expect(headers["ratelimit-reset"]).toBe(headers["retry-after"]);
  expect(api.cookies.has("__Secure-mo_at")).toBe(false);
});
