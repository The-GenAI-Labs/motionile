"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { FormFeedback } from "@/features/auth/components/form-feedback";
import { useAuthFeedback } from "@/features/auth/hooks/use-auth-feedback";
import { MfaCodeInput } from "@/features/mfa/components/mfa-code-input";
import { mfaCodeFormSchema, type MfaCodeFormValues } from "@/features/mfa/schemas/mfa.schema";
import type { MfaMethod } from "@/features/mfa/types/mfa.types";

interface MfaCodeDialogProps {
  id: string;
  triggerLabel: string;
  title: string;
  description: string;
  submitLabel: string;
  allowRecoveryCode?: boolean;
  destructive?: boolean;
  onSubmit: (input: { code: string; method: MfaMethod }) => Promise<unknown>;
}

export function MfaCodeDialog({
  id,
  triggerLabel,
  title,
  description,
  submitLabel,
  allowRecoveryCode = false,
  destructive = false,
  onSubmit,
}: MfaCodeDialogProps) {
  const [open, setOpen] = useState(false);
  const [method, setMethod] = useState<MfaMethod>("totp");
  const [pending, setPending] = useState(false);
  const feedback = useAuthFeedback();
  const form = useForm<MfaCodeFormValues, unknown, MfaCodeFormValues>({
    resolver: zodResolver(mfaCodeFormSchema(method)),
    defaultValues: { code: "" },
  });
  const changeOpen = (next: boolean) => {
    if (pending) return;
    setOpen(next);
    if (!next) {
      form.reset({ code: "" });
      setMethod("totp");
      feedback.setMessage("");
    }
  };
  const submit = form.handleSubmit(async ({ code }) => {
    setPending(true);
    feedback.setMessage("");
    try {
      await onSubmit({ code, method });
      setPending(false);
      setOpen(false);
      form.reset({ code: "" });
      setMethod("totp");
    } catch (error) {
      setPending(false);
      form.reset({ code: "" });
      feedback.fail(error);
    }
  });
  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogTrigger asChild>
        <Button variant={destructive ? "destructive" : "outline"}>{triggerLabel}</Button>
      </DialogTrigger>
      <DialogContent>
        <form
          noValidate
          className="grid gap-4"
          onSubmit={(event) => {
            void submit(event);
          }}
        >
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
          <Controller
            control={form.control}
            name="code"
            render={({ field, fieldState }) => (
              <MfaCodeInput
                id={`${id}-code`}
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
          {allowRecoveryCode ? (
            <Button
              type="button"
              variant="link"
              className="h-auto justify-self-start px-0 text-foreground underline"
              disabled={pending}
              onClick={() => {
                setMethod((current) => (current === "totp" ? "recovery" : "totp"));
                form.reset({ code: "" });
                feedback.setMessage("");
                requestAnimationFrame(() => {
                  form.setFocus("code");
                });
              }}
            >
              {method === "totp" ? "Use a recovery code instead" : "Use your authenticator app"}
            </Button>
          ) : null}
          <FormFeedback message={feedback.message} errorRef={feedback.errorRef} />
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline" disabled={pending}>
                Cancel
              </Button>
            </DialogClose>
            <Button
              type="submit"
              variant={destructive ? "destructive" : "default"}
              disabled={pending || feedback.wait > 0}
              aria-busy={pending}
            >
              {feedback.wait > 0 ? `Try again in ${String(feedback.wait)}s` : submitLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
