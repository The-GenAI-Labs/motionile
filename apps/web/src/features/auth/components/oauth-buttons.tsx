"use client";
import { Button } from "@/components/ui/button";
import { env } from "@/config/env";
import { authErrorMessage } from "@/features/auth/errors";
import { useLinkProvider } from "@/features/auth/hooks/use-auth-mutations";
import type { LegalVersions } from "@/features/consents/types/consents.types";
import { safeNextPath } from "@/lib/auth/routes";
const providers = [
  { id: "google", name: "Google", mark: "G" },
  { id: "github", name: "GitHub", mark: "⌘" },
  { id: "microsoft", name: "Microsoft", mark: "⊞" },
] as const;
export interface OAuthAcceptance {
  accepted: boolean;
  versions: LegalVersions;
}
const startQuery = (next: string, intent: "login" | "link", acceptance?: OAuthAcceptance) =>
  new URLSearchParams({
    next: safeNextPath(next),
    intent,
    ...(acceptance?.accepted
      ? {
          acceptedTermsVersion: acceptance.versions.termsVersion,
          acceptedPrivacyVersion: acceptance.versions.privacyVersion,
        }
      : {}),
  });
export function OAuthButtons({
  next = "/dashboard",
  intent = "login",
  linked = [],
  acceptance,
}: {
  next?: string;
  intent?: "login" | "link";
  linked?: string[];
  acceptance?: OAuthAcceptance;
}) {
  const link = useLinkProvider();
  const blocked = acceptance !== undefined && !acceptance.accepted;
  return (
    <div className="space-y-2">
      {providers
        .filter((provider) => !linked.includes(provider.id))
        .map((provider) =>
          intent === "login" ? (
            blocked ? (
              <Button
                key={provider.id}
                type="button"
                variant={provider.id === "google" ? "default" : "outline"}
                className="h-11 w-full rounded-lg"
                disabled
                aria-describedby="oauth-acceptance-hint"
              >
                <span aria-hidden="true">{provider.mark}</span>Continue with {provider.name}
              </Button>
            ) : (
              <Button
                key={provider.id}
                asChild
                variant={provider.id === "google" ? "default" : "outline"}
                className="h-11 w-full rounded-lg"
              >
                <a
                  href={`${env.NEXT_PUBLIC_API_URL}/v1/auth/oauth/${provider.id}/start?${startQuery(next, intent, acceptance).toString()}`}
                >
                  <span aria-hidden="true">{provider.mark}</span>Continue with {provider.name}
                </a>
              </Button>
            )
          ) : (
            <Button
              key={provider.id}
              type="button"
              variant="outline"
              disabled={link.isPending}
              onClick={() => {
                link.mutate(provider.id);
              }}
            >
              Link {provider.name}
            </Button>
          ),
        )}
      {blocked ? (
        <p id="oauth-acceptance-hint" className="text-sm text-muted-foreground">
          Accept the Terms and Privacy Policy above to continue with a provider.
        </p>
      ) : null}
      {link.error ? <p role="alert">{authErrorMessage(link.error)}</p> : null}
    </div>
  );
}
