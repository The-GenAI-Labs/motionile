"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { CircleCheckIcon, Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { TurnstileField } from "@/components/shared/turnstile-field";
import { Button } from "@/components/ui/button";
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { contactErrorMessage } from "@/features/support/errors";
import { useSendContactMessage } from "@/features/support/hooks/use-send-contact-message";
import {
  buildContactInput,
  CONTACT_BODY_MAX,
  CONTACT_NAME_MAX,
  CONTACT_SUBJECT_MAX,
  contactFormSchema,
  type ContactFormValues,
} from "@/features/support/schemas/support.schema";

const emptyValues: ContactFormValues = { name: "", email: "", subject: "", body: "" };

export function ContactForm() {
  const send = useSendContactMessage();
  const [token, setToken] = useState("");
  const [resetKey, setResetKey] = useState(0);
  const [failure, setFailure] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [engaged, setEngaged] = useState(false);
  const form = useForm<ContactFormValues>({
    resolver: zodResolver(contactFormSchema),
    defaultValues: emptyValues,
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await send.mutateAsync({ input: buildContactInput(values), turnstileToken: token });
      form.reset(emptyValues);
      setSent(true);
    } catch (error) {
      setFailure(contactErrorMessage(error));
    } finally {
      setToken("");
      setResetKey((key) => key + 1);
    }
  });
  if (sent) {
    return (
      <div role="status" className="space-y-3 rounded-lg border bg-surface p-6">
        <p className="flex items-center gap-2 font-medium">
          <CircleCheckIcon aria-hidden="true" className="size-5 text-success" /> Message sent
        </p>
        <p className="text-sm text-subtle-foreground">
          Thank you. We reply by email, usually within two working days.
        </p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            setSent(false);
          }}
        >
          Send another message
        </Button>
      </div>
    );
  }
  return (
    <Form {...form}>
      <form
        noValidate
        aria-label="Contact form"
        className="grid gap-4 rounded-lg border bg-surface p-6"
        onFocus={() => {
          setEngaged(true);
        }}
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField
            control={form.control}
            name="name"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Name</FormLabel>
                <FormControl>
                  <Input autoComplete="name" maxLength={CONTACT_NAME_MAX} {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <FormField
            control={form.control}
            name="email"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Email</FormLabel>
                <FormControl>
                  <Input type="email" autoComplete="email" {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        </div>
        <FormField
          control={form.control}
          name="subject"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Subject</FormLabel>
              <FormControl>
                <Input maxLength={CONTACT_SUBJECT_MAX} {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="body"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Message</FormLabel>
              <FormControl>
                <Textarea rows={6} maxLength={CONTACT_BODY_MAX} {...field} />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        {engaged ? (
          <TurnstileField action="contact" onToken={setToken} resetKey={resetKey} />
        ) : null}
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {failure}
          </p>
        )}
        <div>
          <Button
            type="submit"
            disabled={send.isPending || token === ""}
            aria-busy={send.isPending}
          >
            {send.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Send message
          </Button>
        </div>
      </form>
    </Form>
  );
}
