"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { FieldError, FormFeedback } from "@/features/auth/components/form-feedback";
import { OtpInput } from "@/features/auth/components/otp-input";
import { PasswordInput } from "@/features/auth/components/password-input";
import { useAuthFeedback } from "@/features/auth/hooks/use-auth-feedback";
import { useSignInAgain } from "@/features/auth/hooks/use-auth-mutations";
import { MfaCodeInput } from "@/features/mfa/components/mfa-code-input";
import {
  useReauthenticate,
  useReauthenticationStatus,
  useRequestReauthenticationCode,
} from "@/features/reauthentication/hooks/use-reauthentication";
import {
  METHOD_LABELS,
  METHOD_ORDER,
  preferredMethod,
  type ProofFormValues,
  proofRequest,
  proofSchema,
} from "@/features/reauthentication/schemas/reauthentication.schema";
import { useReauthenticationStore } from "@/features/reauthentication/store/reauthentication.store";
import type { ReauthenticationMethod } from "@/features/reauthentication/types/reauthentication.types";

const TOTP_REUSE_HINT =
  "If you just typed a code from your app for the change you are making, wait for the next code: each code works once.";

export function ReauthenticationDialog() {
  const finish = useReauthenticationStore((state) => state.finish);
  const status = useReauthenticationStatus(true);
  const confirm = useReauthenticate();
  const sendCode = useRequestReauthenticationCode();
  const signInAgain = useSignInAgain();
  const feedback = useAuthFeedback();
  const [chosen, setChosen] = useState<ReauthenticationMethod | null>(null);
  const available = METHOD_ORDER.filter((method) => status.data?.methods.includes(method));
  const method =
    chosen !== null && available.includes(chosen) ? chosen : preferredMethod(available);
  const form = useForm<ProofFormValues, unknown, ProofFormValues>({
    resolver: zodResolver(proofSchema(method ?? "password")),
    defaultValues: { secret: "" },
  });
  const pending = confirm.isPending || sendCode.isPending || signInAgain.isPending;
  const close = (confirmed: boolean) => {
    form.reset({ secret: "" });
    confirm.reset();
    finish(confirmed);
  };
  const choose = (next: ReauthenticationMethod) => {
    setChosen(next);
    form.reset({ secret: "" });
    feedback.setMessage("");
  };
  const submit = form.handleSubmit(async ({ secret }) => {
    if (method === null) return;
    feedback.setMessage("");
    try {
      await confirm.mutateAsync(proofRequest(method, secret));
      close(true);
    } catch (error) {
      form.reset({ secret: "" });
      feedback.fail(error);
    }
  });
  const requestCode = () => {
    feedback.setMessage("");
    void sendCode.mutateAsync().catch(feedback.fail);
  };
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !pending) close(false);
      }}
    >
      <DialogContent>
        <form
          noValidate
          className="grid gap-4"
          onSubmit={(event) => {
            void submit(event);
          }}
        >
          <DialogHeader>
            <DialogTitle>Confirm it is you</DialogTitle>
            <DialogDescription>
              This change protects your account, so Motionile asks you to confirm your identity
              first. The confirmation lasts 10 minutes on this device.
            </DialogDescription>
          </DialogHeader>
          {status.isPending ? <p role="status">Checking how you can confirm…</p> : null}
          {status.error ? (
            <p role="alert" className="text-sm text-destructive">
              We could not load your sign-in methods. Close this and try again.
            </p>
          ) : null}
          {status.data && method === null ? (
            <p role="alert" className="text-sm text-destructive">
              There is no other way to confirm here. Sign in again to make this change.
            </p>
          ) : null}
          {available.length > 1 ? (
            <fieldset className="grid gap-2">
              <legend className="mb-1 text-sm font-medium">Confirm with</legend>
              {available.map((option) => (
                <label key={option} className="flex items-center gap-2 text-sm">
                  <input
                    type="radio"
                    name="reauthentication-method"
                    value={option}
                    checked={method === option}
                    disabled={pending}
                    onChange={() => {
                      choose(option);
                    }}
                  />
                  {METHOD_LABELS[option]}
                </label>
              ))}
            </fieldset>
          ) : null}
          {method === "password" ? (
            <div className="space-y-2">
              <Label htmlFor="reauthentication-password">Current password</Label>
              <PasswordInput
                id="reauthentication-password"
                autoComplete="current-password"
                disabled={pending}
                {...form.register("secret")}
              />
              <FieldError message={form.formState.errors.secret?.message} />
            </div>
          ) : null}
          {method === "otp" ? (
            <div className="space-y-3">
              {sendCode.data ? (
                <>
                  <p>Enter the code we sent to {sendCode.data.destination}.</p>
                  <Controller
                    control={form.control}
                    name="secret"
                    render={({ field }) => (
                      <OtpInput value={field.value} onChange={field.onChange} disabled={pending} />
                    )}
                  />
                  <FieldError message={form.formState.errors.secret?.message} />
                </>
              ) : (
                <p>
                  We will send a six-digit code to{" "}
                  {status.data?.otpDestination ?? "your primary contact"}.
                </p>
              )}
              <Button
                type="button"
                variant="outline"
                disabled={pending || feedback.wait > 0}
                onClick={requestCode}
              >
                {sendCode.data ? "Send a new code" : "Send code"}
              </Button>
            </div>
          ) : null}
          {method === "totp" || method === "recovery" ? (
            <div className="space-y-2">
              <Controller
                key={method}
                control={form.control}
                name="secret"
                render={({ field, fieldState }) => (
                  <MfaCodeInput
                    id={`reauthentication-${method}`}
                    method={method}
                    name={field.name}
                    value={field.value}
                    onChange={field.onChange}
                    onBlur={field.onBlur}
                    ref={field.ref}
                    error={fieldState.error?.message}
                    disabled={pending}
                  />
                )}
              />
              {method === "totp" ? (
                <p className="text-sm text-muted-foreground">{TOTP_REUSE_HINT}</p>
              ) : null}
            </div>
          ) : null}
          <FormFeedback message={feedback.message} errorRef={feedback.errorRef} />
          {status.data ? (
            <p className="text-sm text-muted-foreground">
              {method === null
                ? "You will come back to this page after signing in."
                : "Signed in with Google, Microsoft or another provider? You can sign in again instead."}
            </p>
          ) : null}
          <DialogFooter>
            {status.data ? (
              <Button
                type="button"
                variant={method === null ? "default" : "ghost"}
                disabled={pending}
                aria-busy={signInAgain.isPending}
                onClick={() => {
                  signInAgain.mutate();
                }}
              >
                Sign in again
              </Button>
            ) : null}
            <Button
              type="button"
              variant="outline"
              disabled={pending}
              onClick={() => {
                close(false);
              }}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={
                pending ||
                method === null ||
                feedback.wait > 0 ||
                (method === "otp" && sendCode.data === undefined)
              }
              aria-busy={confirm.isPending}
            >
              {feedback.wait > 0 ? `Try again in ${String(feedback.wait)}s` : "Confirm"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
