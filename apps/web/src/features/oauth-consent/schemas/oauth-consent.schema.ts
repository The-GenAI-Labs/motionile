import { zOauthReadConsentRequestPath } from "@motionile/api-contract";
import { z } from "zod";

import { creditLimitField } from "@/features/integrations/schemas/integrations.schema";
import type {
  ConsentClient,
  ConsentRequest,
} from "@/features/oauth-consent/types/oauth-consent.types";

export const CONSENT_PATH = "/oauth/consent";

export const consentRequestIdSchema = zOauthReadConsentRequestPath.shape.request_id;

export const consentErrorMessages: Readonly<Record<string, string>> = {
  invalid_client:
    "The app that sent you here is not registered with Motionile, or it was blocked. Go back to the app and connect again.",
  invalid_redirect_uri:
    "The app asked to send you to an address it did not register, so Motionile stopped the connection. Go back to the app and connect again.",
  invalid_request:
    "The connection request was incomplete or malformed. Go back to the app and connect again.",
  oauth_request_not_found:
    "This connection request has expired or was already used. Go back to the app and connect again.",
};

export const consentErrorMessage = (code: string): string =>
  consentErrorMessages[code] ??
  "The connection could not be completed. Go back to the app and connect again.";

export const consentFormSchema = (maximum: number) =>
  z.object({
    scopes: z.array(z.string()).min(1, "Keep at least one permission, or deny the connection."),
    dailyCreditLimit: creditLimitField(maximum),
  });

export type ConsentFormValues = z.infer<ReturnType<typeof consentFormSchema>>;

export const initialConsentValues = (request: ConsentRequest): ConsentFormValues => {
  const requested = request.scopes.map((scope) => scope.scope);
  const previous = request.existingGrant?.scopes.filter((scope) => requested.includes(scope));
  const preselected = request.scopes
    .filter((scope) => scope.preselected)
    .map((scope) => scope.scope);
  const scopes =
    previous !== undefined && previous.length > 0
      ? previous
      : preselected.length > 0
        ? preselected
        : requested;
  const limit = Math.min(
    request.existingGrant?.dailyCreditLimit ?? request.dailyCreditLimit.default,
    request.dailyCreditLimit.maximum,
  );
  return { scopes, dailyCreditLimit: String(limit) };
};

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export const isSafeClientRedirect = (redirectUrl: string, client: ConsentClient): boolean => {
  if (!URL.canParse(redirectUrl) || !URL.canParse(client.redirectUri)) {
    return false;
  }
  const target = new URL(redirectUrl);
  const registered = new URL(client.redirectUri);
  const secure =
    target.protocol === "https:" ||
    (target.protocol === "http:" && LOOPBACK_HOSTS.has(target.hostname));
  return (
    secure &&
    target.username === "" &&
    target.password === "" &&
    target.protocol === registered.protocol &&
    target.hostname === registered.hostname &&
    target.pathname === registered.pathname
  );
};
