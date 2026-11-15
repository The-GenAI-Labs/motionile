"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { KeyRoundIcon } from "lucide-react";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";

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
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { mfaResetErrorMessage } from "@/features/admin/errors";
import { useResetUserMfa } from "@/features/admin/hooks/use-admin-users";
import {
  MFA_RESET_REASON_MAX_LENGTH,
  resetMfaFormSchema,
  type ResetMfaFormValues,
} from "@/features/admin/schemas/admin.schema";

export function ResetMfaDialog({ userId }: { userId: string }) {
  const [open, setOpen] = useState(false);
  const reset = useResetUserMfa(userId);
  const form = useForm<ResetMfaFormValues, unknown, ResetMfaFormValues>({
    resolver: zodResolver(resetMfaFormSchema),
    defaultValues: { reason: "" },
  });
  const reason = useWatch({ control: form.control, name: "reason" });
  const reasonError = form.formState.errors.reason?.message;
  const changeOpen = (next: boolean) => {
    if (reset.isPending) return;
    setOpen(next);
    if (!next) {
      form.reset({ reason: "" });
      reset.reset();
    }
  };
  const submit = form.handleSubmit((values) => {
    reset.mutate(values.reason, {
      onSuccess: () => {
        setOpen(false);
        form.reset({ reason: "" });
        reset.reset();
        toast.success("Two-step verification was reset and the user was signed out.");
      },
    });
  });
  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogTrigger asChild>
        <Button variant="outline">
          <KeyRoundIcon aria-hidden="true" /> Reset MFA
        </Button>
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
            <DialogTitle>Reset two-step verification?</DialogTitle>
            <DialogDescription>
              This removes the user&apos;s authenticator and recovery codes and signs them out
              everywhere. They are notified and can set it up again after signing in. Confirm their
              identity with the support process before you continue.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            <Label htmlFor="mfa-reset-reason">Reason</Label>
            <Textarea
              id="mfa-reset-reason"
              maxLength={MFA_RESET_REASON_MAX_LENGTH}
              aria-invalid={reasonError ? true : undefined}
              aria-describedby={
                reasonError
                  ? "mfa-reset-reason-hint mfa-reset-reason-error"
                  : "mfa-reset-reason-hint"
              }
              disabled={reset.isPending}
              {...form.register("reason")}
            />
            <p id="mfa-reset-reason-hint" className="text-sm text-muted-foreground">
              Recorded in the audit log. {reason.length}/{MFA_RESET_REASON_MAX_LENGTH} characters.
            </p>
            {reasonError ? (
              <p id="mfa-reset-reason-error" role="alert" className="text-sm text-destructive">
                {reasonError}
              </p>
            ) : null}
          </div>
          <p role="alert" aria-live="assertive" className="text-sm text-destructive">
            {reset.isError ? mfaResetErrorMessage(reset.error) : ""}
          </p>
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline" disabled={reset.isPending}>
                Cancel
              </Button>
            </DialogClose>
            <Button
              type="submit"
              variant="destructive"
              disabled={reset.isPending}
              aria-busy={reset.isPending}
            >
              Reset MFA
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
