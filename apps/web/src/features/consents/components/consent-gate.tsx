"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { LogoutButton } from "@/features/auth/components/logout-button";
import { useCurrentUser } from "@/features/auth/hooks/use-current-user";
import { consentErrorMessage, isConsentOutdated } from "@/features/consents/errors";
import { useAcceptConsents, useConsentStatus } from "@/features/consents/hooks/use-consents";
import {
  consentAcceptanceSchema,
  type ConsentAcceptanceValues,
} from "@/features/consents/schemas/consents.schema";
import type { ConsentStatus } from "@/features/consents/types/consents.types";

const linkClassName =
  "rounded-sm text-foreground underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

function AcceptanceForm({ status, onOutdated }: { status: ConsentStatus; onOutdated: () => void }) {
  const accept = useAcceptConsents();
  const [failure, setFailure] = useState<string | null>(null);
  const form = useForm<ConsentAcceptanceValues>({
    resolver: zodResolver(consentAcceptanceSchema),
    defaultValues: { accepted: false },
  });
  const accepted = useWatch({ control: form.control, name: "accepted" });
  const acceptError = form.formState.errors.accepted?.message ?? failure ?? undefined;
  const submit = form.handleSubmit(async () => {
    setFailure(null);
    try {
      await accept.mutateAsync({
        termsVersion: status.termsVersion,
        privacyVersion: status.privacyVersion,
      });
    } catch (error) {
      if (isConsentOutdated(error)) {
        onOutdated();
      }
      setFailure(consentErrorMessage(error));
    }
  });
  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <div className="flex items-start gap-3">
        <Checkbox
          id="consent-accept"
          checked={accepted}
          onCheckedChange={(checked) => {
            form.setValue("accepted", checked === true, { shouldValidate: true });
          }}
          aria-describedby={acceptError === undefined ? undefined : "consent-accept-error"}
        />
        <Label htmlFor="consent-accept" className="leading-snug">
          I have read and accept the updated Terms of Service and Privacy Policy.
        </Label>
      </div>
      {acceptError === undefined ? null : (
        <p id="consent-accept-error" role="alert" className="text-sm text-destructive">
          {acceptError}
        </p>
      )}
      <DialogFooter className="sm:justify-between">
        <LogoutButton />
        <Button type="submit" disabled={accept.isPending} aria-busy={accept.isPending}>
          {accept.isPending ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : null}
          Accept and continue
        </Button>
      </DialogFooter>
    </form>
  );
}

export function ConsentGate() {
  const user = useCurrentUser();
  const required = user.data?.consentRequired === true;
  const status = useConsentStatus(required);
  if (!required) {
    return null;
  }
  return (
    <Dialog open>
      <DialogContent
        role="alertdialog"
        showCloseButton={false}
        onEscapeKeyDown={(event) => {
          event.preventDefault();
        }}
        onInteractOutside={(event) => {
          event.preventDefault();
        }}
      >
        <DialogHeader>
          <DialogTitle>We updated our terms</DialogTitle>
          <DialogDescription>
            Please review the current documents and accept them to keep using Motionile. You can
            also sign out.
          </DialogDescription>
        </DialogHeader>
        <ul className="space-y-1 text-sm">
          <li>
            <Link href="/legal/terms" target="_blank" className={linkClassName}>
              Terms of Service
              {status.data ? ` (version ${status.data.termsVersion})` : ""}
              <span className="sr-only"> (opens in a new tab)</span>
            </Link>
          </li>
          <li>
            <Link href="/legal/privacy" target="_blank" className={linkClassName}>
              Privacy Policy
              {status.data ? ` (version ${status.data.privacyVersion})` : ""}
              <span className="sr-only"> (opens in a new tab)</span>
            </Link>
          </li>
        </ul>
        {status.isPending ? (
          <p role="status" className="text-sm text-muted-foreground">
            Loading the current versions…
          </p>
        ) : status.isError ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
            <p>{consentErrorMessage(status.error)}</p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                void status.refetch();
              }}
            >
              Try again
            </Button>
          </div>
        ) : (
          <AcceptanceForm
            key={`${status.data.termsVersion}:${status.data.privacyVersion}`}
            status={status.data}
            onOutdated={() => {
              void status.refetch();
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
