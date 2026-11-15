"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import type { Route } from "next";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { FormFeedback } from "@/features/auth/components/form-feedback";
import { useAuthFeedback } from "@/features/auth/hooks/use-auth-feedback";
import { MfaCodeInput } from "@/features/mfa/components/mfa-code-input";
import { useForgetMfaSecretsOnUnmount, useVerifyMfa } from "@/features/mfa/hooks/use-mfa";
import { mfaCodeFormSchema, type MfaCodeFormValues } from "@/features/mfa/schemas/mfa.schema";
import type { MfaMethod } from "@/features/mfa/types/mfa.types";
import { ApiError } from "@/lib/api/api-error";
import { expiredMfaLoginPath, safeNextPath } from "@/lib/auth/routes";

const EXPIRED_CHALLENGE_CODES = new Set(["invalid_challenge", "unauthenticated"]);

export function MfaChallengeForm({ supportEmail }: { supportEmail: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNextPath(params.get("next"));
  const [method, setMethod] = useState<MfaMethod>("totp");
  const verify = useVerifyMfa();
  const feedback = useAuthFeedback();
  useForgetMfaSecretsOnUnmount();
  const form = useForm<MfaCodeFormValues, unknown, MfaCodeFormValues>({
    resolver: zodResolver(mfaCodeFormSchema(method)),
    defaultValues: { code: "" },
  });
  const busy = verify.isPending;
  const submit = form.handleSubmit(async ({ code }) => {
    if (busy || feedback.wait > 0) return;
    feedback.setMessage("");
    try {
      await verify.mutateAsync({ code, method });
      router.replace(next as Route);
      router.refresh();
    } catch (error) {
      const normalized = ApiError.from(error);
      if (EXPIRED_CHALLENGE_CODES.has(normalized.code)) {
        router.replace(expiredMfaLoginPath(next) as Route);
        return;
      }
      form.reset({ code: "" });
      feedback.fail(normalized);
    }
  });
  const switchMethod = () => {
    setMethod((current) => (current === "totp" ? "recovery" : "totp"));
    form.reset({ code: "" });
    feedback.setMessage("");
    requestAnimationFrame(() => {
      form.setFocus("code");
    });
  };
  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-5xl leading-[1.05] font-normal tracking-[-0.01em] italic">
          Two-step verification
        </h1>
        <p className="mt-3 text-muted-foreground">
          {method === "totp"
            ? "Enter the code from your authenticator app to finish signing in."
            : "Enter one of the recovery codes you saved when you set up two-step verification."}
        </p>
      </div>
      <form
        noValidate
        className="space-y-4"
        aria-label={method === "totp" ? "Authenticator code" : "Recovery code"}
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <Controller
          control={form.control}
          name="code"
          render={({ field, fieldState }) => (
            <MfaCodeInput
              id="mfa-code"
              method={method}
              name={field.name}
              value={field.value}
              onChange={field.onChange}
              onBlur={field.onBlur}
              ref={field.ref}
              error={fieldState.error?.message}
              disabled={busy}
            />
          )}
        />
        <FormFeedback message={feedback.message} errorRef={feedback.errorRef} />
        <Button
          type="submit"
          variant="brand"
          className="h-11 w-full rounded-lg"
          disabled={busy || feedback.wait > 0}
          aria-busy={busy}
        >
          {feedback.wait > 0 ? `Try again in ${String(feedback.wait)}s` : "Verify and sign in"}
        </Button>
      </form>
      <Button
        type="button"
        variant="link"
        className="h-auto px-0 text-foreground underline"
        onClick={switchMethod}
      >
        {method === "totp" ? "Use a recovery code" : "Use your authenticator app"}
      </Button>
      <div className="space-y-3 border-t border-foreground/10 pt-6 text-sm text-muted-foreground">
        <p>
          Lost your authenticator and your recovery codes?{" "}
          <a className="text-foreground underline" href={`mailto:${supportEmail}`}>
            Contact support
          </a>{" "}
          to restore access.
        </p>
        <p>
          <Link
            className="text-foreground underline"
            href={`/login?next=${encodeURIComponent(next)}`}
          >
            Back to sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
