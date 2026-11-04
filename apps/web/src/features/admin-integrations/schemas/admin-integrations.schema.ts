import { zAuthMethodName, zRegistrationTypeName } from "@motionile/api-contract";
import { z } from "zod";

import type {
  AuthMethod,
  ClientCreateInput,
  ClientFilters,
  RegistrationType,
} from "@/features/admin-integrations/types/admin-integrations.types";

export const CLIENTS_PAGE_SIZE = 25;

export const BLOCK_REASON_MAX = 500;

export const CLIENT_NAME_MAX = 200;

export const MAX_REDIRECT_URIS = 20;

export const REGISTRATION_TYPES = zRegistrationTypeName.options;

export const AUTH_METHODS = zAuthMethodName.options;

export const registrationTypeLabels = {
  dynamic: "Dynamic registration",
  metadata_document: "Metadata document",
  manual: "Created by an admin",
} as const satisfies Readonly<Record<RegistrationType, string>>;

export const authMethodLabels = {
  none: "Public client (PKCE only)",
  client_secret_post: "Client secret in the request body",
  client_secret_basic: "Client secret with HTTP Basic",
} as const satisfies Readonly<Record<AuthMethod, string>>;

const isRegistrationType = (value: string): value is RegistrationType =>
  (REGISTRATION_TYPES as readonly string[]).includes(value);

const booleanFilter = (value: string): boolean | undefined =>
  value === "true" ? true : value === "false" ? false : undefined;

export const clientFiltersFrom = (values: {
  query: string;
  registrationType: string;
  verified: string;
  blocked: string;
}): ClientFilters => {
  const query = values.query.trim();
  const verified = booleanFilter(values.verified);
  const blocked = booleanFilter(values.blocked);
  return {
    ...(query === "" ? {} : { query: query.slice(0, 200) }),
    ...(isRegistrationType(values.registrationType)
      ? { registrationType: values.registrationType }
      : {}),
    ...(verified === undefined ? {} : { verified }),
    ...(blocked === undefined ? {} : { blocked }),
  };
};

export const blockFormSchema = z.object({
  reason: z
    .string()
    .trim()
    .min(1, "Give a reason. It is recorded in the audit log.")
    .max(BLOCK_REASON_MAX, `Use at most ${String(BLOCK_REASON_MAX)} characters.`),
});

export type BlockFormValues = z.infer<typeof blockFormSchema>;

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export const isAllowedRedirectUri = (value: string): boolean => {
  if (!URL.canParse(value)) {
    return false;
  }
  const url = new URL(value);
  if (url.hash !== "" || url.username !== "" || url.password !== "") {
    return false;
  }
  return (
    url.protocol === "https:" || (url.protocol === "http:" && LOOPBACK_HOSTS.has(url.hostname))
  );
};

export const splitRedirectUris = (value: string): string[] =>
  value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line !== "");

const optionalHttpsUrl = z
  .string()
  .trim()
  .refine(
    (value) => value === "" || (URL.canParse(value) && new URL(value).protocol === "https:"),
    "Enter an https address or leave it empty.",
  );

export const clientFormSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Enter the client name users will see.")
    .max(CLIENT_NAME_MAX, `Use at most ${String(CLIENT_NAME_MAX)} characters.`),
  redirectUris: z.string().superRefine((value, context) => {
    const uris = splitRedirectUris(value);
    if (uris.length === 0) {
      context.addIssue({ code: "custom", message: "Enter at least one redirect address." });
    } else if (uris.length > MAX_REDIRECT_URIS) {
      context.addIssue({
        code: "custom",
        message: `Enter at most ${String(MAX_REDIRECT_URIS)} redirect addresses.`,
      });
    } else if (!uris.every(isAllowedRedirectUri)) {
      context.addIssue({
        code: "custom",
        message:
          "Every redirect address must use https, or http on localhost or 127.0.0.1, without a fragment.",
      });
    }
  }),
  tokenEndpointAuthMethod: zAuthMethodName,
  clientUri: optionalHttpsUrl,
  verified: z.boolean(),
});

export type ClientFormValues = z.infer<typeof clientFormSchema>;

export const buildClientInput = (values: ClientFormValues): ClientCreateInput => ({
  name: values.name.trim(),
  redirectUris: [...new Set(splitRedirectUris(values.redirectUris))],
  tokenEndpointAuthMethod: values.tokenEndpointAuthMethod,
  verified: values.verified,
  ...(values.clientUri.trim() === "" ? {} : { clientUri: values.clientUri.trim() }),
});
