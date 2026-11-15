"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useRef, useState } from "react";
import { Controller, useForm } from "react-hook-form";

import { SecretReveal } from "@/components/shared/secret-reveal";
import { Button } from "@/components/ui/button";
import { FormFeedback } from "@/features/auth/components/form-feedback";
import { useAuthFeedback } from "@/features/auth/hooks/use-auth-feedback";
import { LazyTotpQrCode } from "@/features/mfa/components/lazy-totp-qr-code";
import { MfaCodeInput } from "@/features/mfa/components/mfa-code-input";
import { type MfaCodeFormValues, totpCodeFormSchema } from "@/features/mfa/schemas/mfa.schema";
import type { TotpSetup } from "@/features/mfa/types/mfa.types";
import { ApiError } from "@/lib/api/api-error";

interface TotpEnrollmentProps {
  setup: TotpSetup;
  confirming: boolean;
  restarting: boolean;
  onConfirm: (code: string) => Promise<unknown>;
  onRestart: () => void;
  onCancel: () => void;
  onAlreadyEnrolled: () => void;
}

export function TotpEnrollment({
  setup,
  confirming,
  restarting,
  onConfirm,
  onRestart,
  onCancel,
  onAlreadyEnrolled,
}: TotpEnrollmentProps) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [expired, setExpired] = useState(false);
  const feedback = useAuthFeedback();
  const form = useForm<MfaCodeFormValues, unknown, MfaCodeFormValues>({
    resolver: zodResolver(totpCodeFormSchema),
    defaultValues: { code: "" },
  });
  useEffect(() => {
    headingRef.current?.focus();
  }, []);
  const submit = form.handleSubmit(async ({ code }) => {
    feedback.setMessage("");
    try {
      await onConfirm(code);
    } catch (error) {
      const normalized = ApiError.from(error);
      form.reset({ code: "" });
      if (normalized.code === "mfa_already_enrolled") {
        onAlreadyEnrolled();
        return;
      }
      setExpired(normalized.code === "mfa_setup_required");
      feedback.fail(normalized);
    }
  });
  return (
    <div className="space-y-6">
      <h3
        ref={headingRef}
        tabIndex={-1}
        className="text-lg font-semibold outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
      >
        Set up your authenticator app
      </h3>
      <ol className="space-y-6">
        <li className="space-y-3">
          <p className="font-medium">1. Scan this QR code with your authenticator app.</p>
          <LazyTotpQrCode uri={setup.otpauthUri} />
        </li>
        <li className="space-y-3">
          <p className="font-medium">2. Cannot scan it? Enter this key in the app instead.</p>
          <SecretReveal
            label="Setup key"
            value={setup.secret}
            warning="Keep this key private. Anyone who has it can create your sign-in codes."
          />
        </li>
        <li className="space-y-3">
          <p className="font-medium">3. Enter the six-digit code the app shows.</p>
          <form
            noValidate
            aria-label="Confirm your authenticator app"
            className="space-y-4"
            onSubmit={(event) => {
              void submit(event);
            }}
          >
            <Controller
              control={form.control}
              name="code"
              render={({ field, fieldState }) => (
                <MfaCodeInput
                  id="mfa-enrollment-code"
                  method="totp"
                  name={field.name}
                  value={field.value}
                  onChange={field.onChange}
                  onBlur={field.onBlur}
                  ref={field.ref}
                  error={fieldState.error?.message}
                  disabled={confirming}
                />
              )}
            />
            <FormFeedback message={feedback.message} errorRef={feedback.errorRef} />
            <div className="flex flex-wrap gap-2">
              <Button
                type="submit"
                disabled={confirming || feedback.wait > 0}
                aria-busy={confirming}
              >
                {feedback.wait > 0
                  ? `Try again in ${String(feedback.wait)}s`
                  : "Turn on two-step verification"}
              </Button>
              {expired ? (
                <Button type="button" variant="outline" disabled={restarting} onClick={onRestart}>
                  Get a new key
                </Button>
              ) : null}
              <Button type="button" variant="ghost" disabled={confirming} onClick={onCancel}>
                Cancel setup
              </Button>
            </div>
          </form>
        </li>
      </ol>
    </div>
  );
}
