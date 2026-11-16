import { type APIResponse, expect } from "@playwright/test";

import { ALLOWED_ORIGIN } from "../security/api/support.js";
import type { AuthApi, UploadPart } from "./auth.js";
import type { Caller } from "./workspace-api.js";

export type FormValue = string | UploadPart;

function headersOf(auth: AuthApi): Record<string, string> {
  return {
    Origin: ALLOWED_ORIGIN,
    "X-Forwarded-For": auth.ip,
    "X-CSRF-Token": auth.cookies.get("__Secure-mo_csrf") ?? "",
    Cookie: [...auth.cookies].map(([name, value]) => `${name}=${value}`).join("; "),
  };
}

async function sendOnce(
  auth: AuthApi,
  method: string,
  path: string,
  fields: Record<string, FormValue>,
): Promise<APIResponse> {
  return auth.request.fetch(new URL(path, auth.baseUrl).toString(), {
    method,
    multipart: fields,
    maxRedirects: 0,
    headers: headersOf(auth),
  });
}

export async function sendForm(
  caller: Caller,
  method: string,
  path: string,
  fields: Record<string, FormValue>,
): Promise<APIResponse> {
  const response = await sendOnce(caller.auth, method, path, fields);
  if (response.status() !== 401) return response;
  expect((await caller.auth.send("POST", "/v1/auth/refresh")).status()).toBe(204);
  return sendOnce(caller.auth, method, path, fields);
}
