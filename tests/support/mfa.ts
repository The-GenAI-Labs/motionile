import { createHmac } from "node:crypto";

import { type APIResponse, expect } from "@playwright/test";

import type { Problem } from "../security/api/support.js";
import type { AuthApi } from "./auth.js";

const BASE32_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const PERIOD_SECONDS = 30;
const DIGITS_MODULUS = 1_000_000;
const WRONG_CANDIDATES = ["000000", "111111", "222222", "333333"];

export const MFA_COOKIE = "__Secure-mo_mfa";

export interface Enrolment {
  secret: Buffer;
  recoveryCodes: string[];
}

export function base32Decode(value: string): Buffer {
  const bytes: number[] = [];
  let buffered = 0;
  let bits = 0;
  for (const character of value.replace(/=+$/, "").toUpperCase()) {
    const index = BASE32_ALPHABET.indexOf(character);
    if (index < 0) throw new Error("The secret is not base32");
    buffered = ((buffered << 5) | index) & 0xfff;
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes.push((buffered >>> bits) & 0xff);
    }
  }
  return Buffer.from(bytes);
}

export function totpAt(secret: Buffer, step: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", secret).update(counter).digest();
  const offset = (digest[digest.length - 1] ?? 0) & 0x0f;
  const binary = digest.readUInt32BE(offset) & 0x7fffffff;
  return String(binary % DIGITS_MODULUS).padStart(6, "0");
}

export function currentStep(): number {
  return Math.floor(Date.now() / 1000 / PERIOD_SECONDS);
}

export function totp(secret: Buffer): string {
  return totpAt(secret, currentStep());
}

export function wrongCode(secret: Buffer): string {
  const step = currentStep();
  const window = new Set([step - 1, step, step + 1].map((value) => totpAt(secret, value)));
  const wrong = WRONG_CANDIDATES.find((candidate) => !window.has(candidate));
  if (wrong === undefined) throw new Error("No wrong code candidate is available");
  return wrong;
}

export async function enrol(api: AuthApi): Promise<Enrolment> {
  const setup = await api.send("POST", "/v1/auth/mfa/totp/setup");
  expect(setup.status()).toBe(200);
  const { secret } = (await setup.json()) as { secret: string };
  const key = base32Decode(secret);
  const confirmed = await api.send("POST", "/v1/auth/mfa/totp/confirm", { code: totp(key) });
  expect(confirmed.status()).toBe(200);
  const { recoveryCodes } = (await confirmed.json()) as { recoveryCodes: string[] };
  return { secret: key, recoveryCodes };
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
