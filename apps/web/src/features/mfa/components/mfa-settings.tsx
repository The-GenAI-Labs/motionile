"use client";

import Link from "next/link";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { authErrorMessage } from "@/features/auth/errors";
import { MfaCodeDialog } from "@/features/mfa/components/mfa-code-dialog";
import { RecoveryCodesPanel } from "@/features/mfa/components/recovery-codes-panel";
import { TotpEnrollment } from "@/features/mfa/components/totp-enrollment";
import {
  useConfirmTotp,
  useDisableMfa,
  useForgetMfaSecretsOnUnmount,
  useMfaStatus,
  useRefreshMfaStatus,
  useRegenerateRecoveryCodes,
  useSetupTotp,
} from "@/features/mfa/hooks/use-mfa";
import type { MfaMethod, MfaStatus } from "@/features/mfa/types/mfa.types";
import { ApiError } from "@/lib/api/api-error";

const LOW_RECOVERY_CODES = 3;

function RequirementNotice({
  status,
  enrollmentRequired,
  justEnrolled,
}: {
  status: MfaStatus;
  enrollmentRequired: boolean;
  justEnrolled: boolean;
}) {
  if (status.required && !status.enrolled)
    return (
      <div role="note" className="rounded-lg border bg-elevated p-4 text-sm">
        <p className="font-medium">Your role requires two-step verification.</p>
        <p className="mt-1 text-muted-foreground">
          Set it up below to use the admin console. Until then, admin pages and actions stay locked.
        </p>
      </div>
    );
  if (status.enrolled && status.required && (enrollmentRequired || justEnrolled))
    return (
      <div role="note" className="rounded-lg border bg-elevated p-4 text-sm">
        <p className="font-medium">Two-step verification is on.</p>
        <p className="mt-1 text-muted-foreground">
          You can use the admin console now. If it still refuses access, sign out and sign in again
          with your authenticator app.
        </p>
        <Link href="/admin" className="mt-2 inline-block underline">
          Go to the admin console
        </Link>
      </div>
    );
  return null;
}

function EnrolledSummary({
  status,
  onRegenerate,
  onDisable,
}: {
  status: MfaStatus;
  onRegenerate: (code: string) => Promise<unknown>;
  onDisable: (input: { code: string; method: MfaMethod }) => Promise<unknown>;
}) {
  return (
    <div className="space-y-6">
      <dl className="grid gap-4 sm:grid-cols-3">
        <div>
          <dt className="text-sm text-muted-foreground">Status</dt>
          <dd className="font-medium">On</dd>
        </div>
        <div>
          <dt className="text-sm text-muted-foreground">Turned on</dt>
          <dd>
            {status.confirmedAt ? (
              <time dateTime={status.confirmedAt}>
                {new Date(status.confirmedAt).toLocaleDateString()}
              </time>
            ) : (
              "Unknown"
            )}
          </dd>
        </div>
        <div>
          <dt className="text-sm text-muted-foreground">Recovery codes left</dt>
          <dd className="font-mono">{status.recoveryCodesRemaining}</dd>
        </div>
      </dl>
      {status.recoveryCodesRemaining <= LOW_RECOVERY_CODES ? (
        <p role="note" className="text-sm">
          You are running low on recovery codes. Create new ones so you can still sign in if you
          lose your authenticator.
        </p>
      ) : null}
      <div className="flex flex-wrap gap-3">
        <MfaCodeDialog
          id="regenerate-recovery-codes"
          triggerLabel="Create new recovery codes"
          title="Create new recovery codes?"
          description="Enter a code from your authenticator app. Your current recovery codes stop working as soon as the new ones are created."
          submitLabel="Create new codes"
          onSubmit={({ code }) => onRegenerate(code)}
        />
        {status.required ? null : (
          <MfaCodeDialog
            id="disable-mfa"
            triggerLabel="Turn off two-step verification"
            title="Turn off two-step verification?"
            description="Signing in will only need your password, a one-time code or a linked account. Your recovery codes will be deleted."
            submitLabel="Turn off"
            allowRecoveryCode
            destructive
            onSubmit={onDisable}
          />
        )}
      </div>
      {status.required ? (
        <p className="text-sm text-muted-foreground">
          Your role requires two-step verification, so it cannot be turned off. An administrator can
          reset it if you lose your authenticator and your recovery codes.
        </p>
      ) : null}
    </div>
  );
}

export function MfaSettings({ enrollmentRequired = false }: { enrollmentRequired?: boolean }) {
  const status = useMfaStatus();
  const setup = useSetupTotp();
  const confirm = useConfirmTotp();
  const regenerate = useRegenerateRecoveryCodes();
  const disable = useDisableMfa();
  const refreshStatus = useRefreshMfaStatus();
  const [justEnrolled, setJustEnrolled] = useState(false);
  const disableMfa = async (input: { code: string; method: MfaMethod }) => {
    try {
      await disable.mutateAsync(input);
    } catch (error) {
      if (ApiError.from(error).code === "mfa_required_by_role") void refreshStatus();
      throw error;
    }
  };
  useForgetMfaSecretsOnUnmount();
  const forgetSecrets = () => {
    setup.reset();
    confirm.reset();
    regenerate.reset();
  };
  const startSetup = () => {
    confirm.reset();
    disable.reset();
    setup.mutate(undefined, {
      onError: (error) => {
        if (ApiError.from(error).code === "mfa_already_enrolled") void refreshStatus();
      },
    });
  };
  const renderBody = () => {
    if (status.isPending) return <p role="status">Loading two-step verification…</p>;
    if (status.isError)
      return (
        <div className="space-y-3">
          <p role="alert">{authErrorMessage(status.error)}</p>
          <Button
            variant="outline"
            onClick={() => {
              void status.refetch();
            }}
          >
            Try again
          </Button>
        </div>
      );
    if (confirm.data)
      return (
        <RecoveryCodesPanel
          codes={confirm.data.recoveryCodes}
          title="Save your recovery codes"
          intro="Two-step verification is on. Every other device was signed out. If you lose your authenticator app, use one of these codes to sign in."
          onDone={() => {
            forgetSecrets();
            setJustEnrolled(true);
          }}
        />
      );
    if (regenerate.data)
      return (
        <RecoveryCodesPanel
          codes={regenerate.data.recoveryCodes}
          title="Your new recovery codes"
          intro="Your previous recovery codes no longer work."
          onDone={forgetSecrets}
        />
      );
    if (status.data.enrolled)
      return (
        <EnrolledSummary
          status={status.data}
          onRegenerate={(code) => regenerate.mutateAsync({ code })}
          onDisable={disableMfa}
        />
      );
    if (setup.data)
      return (
        <TotpEnrollment
          key={setup.submittedAt}
          setup={setup.data}
          confirming={confirm.isPending}
          restarting={setup.isPending}
          onConfirm={(code) => confirm.mutateAsync({ code })}
          onRestart={startSetup}
          onCancel={forgetSecrets}
          onAlreadyEnrolled={() => {
            forgetSecrets();
            void refreshStatus();
          }}
        />
      );
    return (
      <div className="space-y-4">
        <p className="text-muted-foreground">
          Two-step verification is off. Turn it on to ask for a code from an authenticator app every
          time you sign in, so a stolen password alone cannot open your account.
        </p>
        <Button disabled={setup.isPending} aria-busy={setup.isPending} onClick={startSetup}>
          Set up two-step verification
        </Button>
        {setup.isError ? <p role="alert">{authErrorMessage(setup.error)}</p> : null}
        {disable.isSuccess ? <p role="status">Two-step verification is now off.</p> : null}
      </div>
    );
  };
  return (
    <section
      id="two-step-verification"
      aria-labelledby="mfa-heading"
      className="scroll-mt-24 space-y-4 rounded-xl border bg-surface p-6"
    >
      <h2 id="mfa-heading" className="text-xl font-semibold">
        Two-step verification
      </h2>
      {status.data ? (
        <RequirementNotice
          status={status.data}
          enrollmentRequired={enrollmentRequired}
          justEnrolled={justEnrolled}
        />
      ) : null}
      {renderBody()}
    </section>
  );
}
