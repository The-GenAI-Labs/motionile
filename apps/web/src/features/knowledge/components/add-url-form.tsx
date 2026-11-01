"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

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
import { env } from "@/config/env";
import { knowledgeErrorMessage } from "@/features/knowledge/errors";
import { useAddUrlSource } from "@/features/knowledge/hooks/use-sources";
import { urlFormSchema, type UrlFormValues } from "@/features/knowledge/schemas/knowledge.schema";

const ALLOW_LOCAL_HTTP = env.NEXT_PUBLIC_PROVIDERS_MODE === "fake";

export function AddUrlForm() {
  const add = useAddUrlSource();
  const [failure, setFailure] = useState<unknown>(null);
  const form = useForm<UrlFormValues>({
    resolver: zodResolver(urlFormSchema(ALLOW_LOCAL_HTTP)),
    defaultValues: { url: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await add.mutateAsync(values.url.trim());
      toast.success("Page added. Motionile is reading it now.");
      form.reset({ url: "" });
    } catch (error) {
      setFailure(error);
    }
  });
  return (
    <Form {...form}>
      <form
        noValidate
        aria-label="Add a web page"
        className="space-y-4"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <FormField
          control={form.control}
          name="url"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Web page address</FormLabel>
              <FormControl>
                <Input
                  type="url"
                  inputMode="url"
                  autoComplete="off"
                  placeholder="https://example.com/article"
                  {...field}
                />
              </FormControl>
              <FormDescription>
                Public pages only, starting with https://. Pages that need a sign-in cannot be read.
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {knowledgeErrorMessage(failure)}
          </p>
        )}
        <Button type="submit" disabled={add.isPending} aria-busy={add.isPending}>
          {add.isPending ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : null}
          Add page
        </Button>
      </form>
    </Form>
  );
}
