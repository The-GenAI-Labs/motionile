"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ExternalLinkIcon, Loader2Icon } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useForm } from "react-hook-form";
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
import { publishingErrorMessage } from "@/features/publishing/errors";
import { useConnectWithKey } from "@/features/publishing/hooks/use-accounts";
import {
  emptyKeyFormValues,
  keyCredentials,
  keyFormSchema,
  type KeyFormValues,
} from "@/features/publishing/schemas/publishing.schema";
import type { KeyForm, PlatformInfo } from "@/features/publishing/types/publishing.types";
import { ApiError } from "@/lib/api/api-error";

interface KeyConnectDialogProps {
  platform: PlatformInfo;
  keyForm: KeyForm;
  trigger: ReactNode;
}

const inputType = (kind: "text" | "url" | "secret"): "text" | "url" | "password" =>
  kind === "secret" ? "password" : kind;

export function KeyConnectDialog({ platform, keyForm, trigger }: KeyConnectDialogProps) {
  const [open, setOpen] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
  const connect = useConnectWithKey();
  const form = useForm<KeyFormValues>({
    resolver: zodResolver(keyFormSchema(platform)),
    defaultValues: emptyKeyFormValues(platform),
  });
  const { isSubmitting } = form.formState;

  const changeOpen = (next: boolean) => {
    if (isSubmitting) {
      return;
    }
    setOpen(next);
    if (!next) {
      setFailure(null);
      form.reset(emptyKeyFormValues(platform));
    }
  };

  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await connect.mutateAsync({ platform: platform.id, credentials: keyCredentials(values) });
    } catch (error) {
      const problem = ApiError.from(error);
      let mapped = false;
      for (const field of keyForm.fields) {
        const message = problem.fieldError(`credentials.${field.name}`);
        if (message !== undefined) {
          form.setError(field.name, { message });
          mapped = true;
        }
      }
      setFailure(mapped ? null : error);
      return;
    }
    toast.success(`${platform.name} connected`);
    setOpen(false);
    form.reset(emptyKeyFormValues(platform));
  });

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{`Connect ${platform.name}`}</DialogTitle>
          <DialogDescription>{platform.access}</DialogDescription>
        </DialogHeader>
        <section aria-label={`How to find your ${platform.name} key`} className="space-y-2">
          <h3 className="text-sm font-medium">Where to find it</h3>
          <ol className="ml-5 list-decimal space-y-1 text-sm text-subtle-foreground">
            {keyForm.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
          <a
            href={keyForm.helpUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-sm text-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
          >
            {keyForm.helpLabel}
            <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
            <span className="sr-only">(opens in a new tab)</span>
          </a>
        </section>
        <Form {...form}>
          <form
            noValidate
            aria-label={`Connect ${platform.name} with a key`}
            className="grid gap-4"
            onSubmit={(event) => {
              void submit(event);
            }}
          >
            {keyForm.fields.map((item) => (
              <FormField
                key={item.name}
                control={form.control}
                name={item.name}
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>{item.label}</FormLabel>
                    <FormControl>
                      <Input
                        type={inputType(item.kind)}
                        inputMode={item.kind === "url" ? "url" : undefined}
                        autoComplete={item.autoComplete}
                        autoCapitalize="none"
                        spellCheck={false}
                        placeholder={item.placeholder}
                        {...field}
                      />
                    </FormControl>
                    <FormDescription>{item.hint}</FormDescription>
                    <FormMessage />
                  </FormItem>
                )}
              />
            ))}
            {failure === null ? null : (
              <p role="alert" className="text-sm text-destructive">
                {publishingErrorMessage(failure)}
              </p>
            )}
            <DialogFooter>
              <DialogClose asChild>
                <Button type="button" variant="outline" disabled={isSubmitting}>
                  Cancel
                </Button>
              </DialogClose>
              <Button type="submit" disabled={isSubmitting} aria-busy={isSubmitting}>
                {isSubmitting ? (
                  <Loader2Icon
                    aria-hidden="true"
                    className="animate-spin motion-reduce:animate-none"
                  />
                ) : null}
                Verify and connect
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
