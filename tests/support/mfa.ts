import { createHmac } from "node:crypto";

import { type APIResponse, expect } from "@playwright/test";

import type { Problem } from "../security/api/support.js";
import type { AuthApi } from "./auth.js";

const BASE32_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const STEP_SECONDS = 30;
const DIGITS = 6;
const STEP_WAIT_TIMEOUT_MS = 40000;
const WRONG_CANDIDATES = ["000000", "111111", "222222", "333333"];

export const MFA_COOKIE = "__Secure-mo_mfa";

export interface Enrolment {
  secret: string;
  recoveryCodes: string[];
  step: number;
}

const enrolments = new WeakMap<AuthApi, Enrolment>();

function base32Decode(secret: string): Buffer {
  const bytes: number[] = [];
  let buffered = 0;
  let bits = 0;
  for (const character of secret.replace(/[\s=]/g, "").toUpperCase()) {
    const index = BASE32_ALPHABET.indexOf(character);
    if (index < 0) throw new Error("The setup key is not base32.");
    buffered = ((buffered << 5) | index) & 0xfff;
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes.push((buffered >>> bits) & 0xff);
    }
  }
  return Buffer.from(bytes);
}

export function currentStep(now = Date.now()): number {
  return Math.floor(now / 1000 / STEP_SECONDS);
}

export function totpCode(secret: string, step = currentStep()): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", base32Decode(secret)).update(counter).digest();
  const offset = (digest.at(-1) ?? 0) & 0x0f;
  const binary = digest.readUInt32BE(offset) & 0x7fffffff;
  return String(binary % 10 ** DIGITS).padStart(DIGITS, "0");
}

export function wrongCode(secret: string): string {
  const step = currentStep();
  const window = new Set([step - 1, step, step + 1].map((value) => totpCode(secret, value)));
  const wrong = WRONG_CANDIDATES.find((candidate) => !window.has(candidate));
  if (wrong === undefined) throw new Error("No wrong code candidate is available");
  return wrong;
}

async function waitForStepAfter(usedStep: number): Promise<number> {
  await expect
    .poll(() => currentStep(), { timeout: STEP_WAIT_TIMEOUT_MS, intervals: [1000] })
    .toBeGreaterThan(usedStep);
  return currentStep();
}

export async function codeAfter(secret: string, usedStep: number): Promise<string> {
  return totpCode(secret, await waitForStepAfter(usedStep));
}

export async function freshCode(enrolment: Enrolment): Promise<string> {
  enrolment.step = await waitForStepAfter(enrolment.step);
  return totpCode(enrolment.secret, enrolment.step);
}

export function enrolmentOf(api: AuthApi): Enrolment | undefined {
  return enrolments.get(api);
}

export async function enrol(api: AuthApi): Promise<Enrolment> {
  const setup = await api.send("POST", "/v1/auth/mfa/totp/setup");
  expect(setup.status(), await setup.text()).toBe(200);
  const { secret } = (await setup.json()) as { secret: string };
  const step = currentStep();
  const confirmed = await api.send("POST", "/v1/auth/mfa/totp/confirm", {
    code: totpCode(secret, step),
  });
  expect(confirmed.status(), await confirmed.text()).toBe(200);
  const { recoveryCodes } = (await confirmed.json()) as { recoveryCodes: string[] };
  const enrolment: Enrolment = { secret, recoveryCodes, step };
  enrolments.set(api, enrolment);
  return enrolment;
}

export async function signOut(api: AuthApi): Promise<void> {
  expect((await api.send("POST", "/v1/auth/logout")).status()).toBe(204);
  api.cookies.clear();
}

export async function challenged(api: AuthApi): Promise<APIResponse> {
  const login = await api.login();
  expect(login.status()).toBe(403);
  expect(((await login.json()) as Problem).code).toBe("mfa_required");
  expect(api.cookies.get(MFA_COOKIE)).toBeTruthy();
  return login;
}
