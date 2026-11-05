"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { FlagIcon, Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { TurnstileField } from "@/components/shared/turnstile-field";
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
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { needsTurnstile, reportErrorMessage } from "@/features/reports/errors";
import { useCreateReport } from "@/features/reports/hooks/use-create-report";
import {
  buildReportInput,
  REPORT_DETAILS_MAX,
  REPORT_REASONS,
  reportFormSchema,
  type ReportFormValues,
  reportReasonLabels,
} from "@/features/reports/schemas/reports.schema";
import { readAccessExpiry } from "@/lib/auth/cookies";

const hasSessionHint = (): boolean => (readAccessExpiry() ?? 0) > Date.now();

function ReportForm({ shareSlug, onSent }: { shareSlug: string; onSent: () => void }) {
  const report = useCreateReport();
  const [signedIn] = useState(hasSessionHint);
  const [forceTurnstile, setForceTurnstile] = useState(false);
  const [token, setToken] = useState("");
  const [resetKey, setResetKey] = useState(0);
  const [failure, setFailure] = useState<string | null>(null);
  const showTurnstile = !signedIn || forceTurnstile;
  const form = useForm<ReportFormValues>({
    resolver: zodResolver(reportFormSchema),
    defaultValues: { reason: "", details: "", email: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await report.mutateAsync({
        input: buildReportInput(shareSlug, signedIn ? { ...values, email: "" } : values),
        turnstileToken: showTurnstile ? token : null,
        signedIn,
      });
      onSent();
    } catch (error) {
      if (needsTurnstile(error)) {
        setForceTurnstile(true);
      }
      setFailure(reportErrorMessage(error));
    } finally {
      if (showTurnstile) {
        setToken("");
        setResetKey((key) => key + 1);
      }
    }
  });
  return (
    <Form {...form}>
      <form
        noValidate
        className="grid gap-4"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <FormField
          control={form.control}
          name="reason"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Reason</FormLabel>
              <FormControl>
                <NativeSelect {...field}>
                  <option value="">Choose a reason</option>
                  {REPORT_REASONS.map((reason) => (
                    <option key={reason} value={reason}>
                      {reportReasonLabels[reason]}
                    </option>
                  ))}
                </NativeSelect>
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="details"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Details</FormLabel>
              <FormControl>
                <Textarea rows={4} maxLength={REPORT_DETAILS_MAX} {...field} />
              </FormControl>
              <FormDescription>
                What is wrong, and where in the video. Required when you choose Something else.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {signedIn ? null : (
          <FormField
            control={form.control}
            name="email"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Your email (optional)</FormLabel>
                <FormControl>
                  <Input type="email" autoComplete="email" {...field} />
                </FormControl>
                <FormDescription>
                  Only used if a moderator needs to ask you something.
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
        )}
        {showTurnstile ? (
          <TurnstileField action="report" onToken={setToken} resetKey={resetKey} />
        ) : null}
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {failure}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={report.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button
            type="submit"
            disabled={report.isPending || (showTurnstile && token === "")}
            aria-busy={report.isPending}
          >
            {report.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Send report
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function ReportDialog({ shareSlug }: { shareSlug: string }) {
  const [open, setOpen] = useState(false);
  const [sent, setSent] = useState(false);
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) {
          setSent(false);
        }
      }}
    >
      <DialogTrigger asChild>
        <Button variant="ghost" size="sm">
          <FlagIcon aria-hidden="true" /> Report
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{sent ? "Report sent" : "Report this video"}</DialogTitle>
          <DialogDescription>
            {sent
              ? "Thank you. A moderator will review the video and act if it breaks the rules."
              : "Tell us why this video breaks the rules. A moderator reviews every report."}
          </DialogDescription>
        </DialogHeader>
        {sent ? (
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button">Close</Button>
            </DialogClose>
          </DialogFooter>
        ) : open ? (
          <ReportForm
            shareSlug={shareSlug}
            onSent={() => {
              setSent(true);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
