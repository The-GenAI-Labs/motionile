import { zPlatform } from "@motionile/api-contract";
import { z } from "zod";

import { env } from "@/config/env";
import type {
  ConnectionCallback,
  KeyField,
  PlatformInfo,
} from "@/features/publishing/types/publishing.types";

export const ACCOUNTS_PAGE_SIZE = 100;
export const CONNECTIONS_PATH = "/settings/connections";

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export const platformSchema = zPlatform;
export const accountIdSchema = z.uuid();
export const deletionCodeSchema = z.string().regex(/^[A-Za-z0-9_-]{6,128}$/);
export const selectionIdSchema = z.string().regex(/^[A-Za-z0-9_-]{8,128}$/);

const callbackSchema = z.object({
  result: z.enum(["connected", "selection", "denied", "failed"]),
  platform: platformSchema.optional(),
  selection: selectionIdSchema.optional(),
  code: z
    .string()
    .regex(/^[a-z][a-z0-9_]{0,63}$/)
    .optional(),
});

type SearchParams = Readonly<Record<string, string | string[] | undefined>>;

const firstValue = (value: string | string[] | undefined): string | undefined =>
  Array.isArray(value) ? value[0] : value;

export const parseCallback = (params: SearchParams): ConnectionCallback | null => {
  const parsed = callbackSchema.safeParse({
    result: firstValue(params["result"]),
    platform: firstValue(params["platform"]),
    selection: firstValue(params["selection"]),
    code: firstValue(params["code"]),
  });
  if (!parsed.success) {
    return null;
  }
  const { result, platform, selection, code } = parsed.data;
  if (result === "selection" && (selection === undefined || platform === undefined)) {
    return null;
  }
  return {
    result,
    platform: platform ?? null,
    selection: selection ?? null,
    code: code ?? null,
  };
};

export const isAllowedAuthorizationUrl = (value: string, allowLocalHttp: boolean): boolean => {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return false;
  }
  if (url.username !== "" || url.password !== "") {
    return false;
  }
  if (url.protocol === "https:") {
    return true;
  }
  return allowLocalHttp && url.protocol === "http:" && LOCAL_HOSTS.has(url.hostname);
};

export const authorizationUrlSchema = z
  .string()
  .refine(
    (value) => isAllowedAuthorizationUrl(value, env.NEXT_PUBLIC_PROVIDERS_MODE === "fake"),
    "The platform sent an address Motionile cannot open safely.",
  );

export const isHttpsUrl = (value: string): boolean => {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.username === "" && url.password === "";
  } catch {
    return false;
  }
};

const fieldSchema = (field: KeyField) => {
  let base = z.string().trim().max(field.maxLength, `${field.label} is too long.`);
  if (field.required) {
    base = base.min(1, `${field.label} is required.`);
  }
  const { format } = field;
  return base
    .refine(
      (value) => value === "" || field.kind !== "url" || isHttpsUrl(value),
      "Enter an address that starts with https://.",
    )
    .refine(
      (value) => value === "" || format === undefined || format.pattern.test(value),
      format?.message ?? "",
    );
};

export const keyFormSchema = (platform: PlatformInfo) =>
  z.object(
    Object.fromEntries(
      (platform.keyForm?.fields ?? []).map((field) => [field.name, fieldSchema(field)]),
    ),
  );

export const keyCredentials = (values: KeyFormValues): Record<string, string> =>
  Object.fromEntries(
    Object.entries(values)
      .map(([name, value]): [string, string] => [name, value.trim()])
      .filter(([, value]) => value !== ""),
  );

export type KeyFormValues = Record<string, string>;

export const emptyKeyFormValues = (platform: PlatformInfo): KeyFormValues =>
  Object.fromEntries((platform.keyForm?.fields ?? []).map((field) => [field.name, ""]));
