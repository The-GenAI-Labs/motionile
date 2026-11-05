"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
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
import { Textarea } from "@/components/ui/textarea";
import { reportErrorMessage } from "@/features/reports/errors";
import { useCreateReport } from "@/features/reports/hooks/use-create-report";
import {
  buildVoiceMisuseInput,
  REPORT_DETAILS_MAX,
  voiceMisuseFormSchema,
  type VoiceMisuseFormValues,
} from "@/features/reports/schemas/reports.schema";

export function VoiceMisuseReport() {
  const report = useCreateReport();
  const [failure, setFailure] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const form = useForm<VoiceMisuseFormValues>({
    resolver: zodResolver(voiceMisuseFormSchema),
    defaultValues: { link: "", details: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    setSent(false);
    try {
      await report.mutateAsync({
        input: buildVoiceMisuseInput(values),
        turnstileToken: null,
        signedIn: true,
      });
      form.reset();
      setSent(true);
    } catch (error) {
      setFailure(reportErrorMessage(error));
    }
  });
  return (
    <section
      aria-labelledby="voice-misuse-title"
      className="space-y-4 rounded-xl border bg-surface p-6"
    >
      <div className="space-y-1">
        <h2 id="voice-misuse-title" className="text-lg font-semibold">
          Report a misused voice
        </h2>
        <p className="max-w-2xl text-sm text-muted-foreground">
          If a shared Motionile video uses your voice, or someone else&apos;s, without permission,
          tell us. A moderator reviews the video and can disable it and the cloned voice.
        </p>
      </div>
      <Form {...form}>
        <form
          noValidate
          aria-label="Report a misused voice"
          className="grid max-w-2xl gap-4"
          onSubmit={(event) => {
            void submit(event);
          }}
        >
          <FormField
            control={form.control}
            name="link"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Video link</FormLabel>
                <FormControl>
                  <Input inputMode="url" autoComplete="off" {...field} />
                </FormControl>
                <FormDescription>
                  The address of the shared video page, ending in /v/ and a code.
                </FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="details"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Whose voice is it, and what is wrong?</FormLabel>
                <FormControl>
                  <Textarea rows={4} maxLength={REPORT_DETAILS_MAX} {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          {failure === null ? null : (
            <p role="alert" className="text-sm text-destructive">
              {failure}
            </p>
          )}
          {sent ? (
            <p role="status" className="text-sm">
              Report sent. A moderator will review it.
            </p>
          ) : null}
          <div>
            <Button type="submit" disabled={report.isPending} aria-busy={report.isPending}>
              {report.isPending ? (
                <Loader2Icon
                  aria-hidden="true"
                  className="animate-spin motion-reduce:animate-none"
                />
              ) : null}
              Send report
            </Button>
          </div>
        </form>
      </Form>
    </section>
  );
}
