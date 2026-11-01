"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon } from "lucide-react";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { DialogClose, DialogFooter } from "@/components/ui/dialog";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { NativeSelect } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { memoryErrorMessage } from "@/features/memory/errors";
import {
  memoryFormSchema,
  type MemoryFormValues,
  memoryKindHints,
  memoryKindLabels,
  memoryKinds,
  parseKind,
} from "@/features/memory/schemas/memory.schema";
import type { MemoryKind } from "@/features/memory/types/memory.types";

interface MemoryFormProps {
  maxLength: number;
  initialContent: string;
  initialKind: MemoryKind;
  showKind: boolean;
  submitLabel: string;
  onSubmit: (values: { content: string; kind: MemoryKind }) => Promise<void>;
}

export function MemoryForm({
  maxLength,
  initialContent,
  initialKind,
  showKind,
  submitLabel,
  onSubmit,
}: MemoryFormProps) {
  const [failure, setFailure] = useState<unknown>(null);
  const form = useForm<MemoryFormValues>({
    resolver: zodResolver(memoryFormSchema(maxLength)),
    defaultValues: { kind: initialKind, content: initialContent },
  });
  const { isSubmitting } = form.formState;
  const length = useWatch({ control: form.control, name: "content" }).trim().length;
  const kind = useWatch({ control: form.control, name: "kind" });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await onSubmit({ content: values.content.trim(), kind: values.kind });
    } catch (error) {
      setFailure(error);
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
        {showKind ? (
          <FormField
            control={form.control}
            name="kind"
            render={({ field }) => (
              <FormItem>
                <FormLabel>Type</FormLabel>
                <FormControl>
                  <NativeSelect
                    name={field.name}
                    ref={field.ref}
                    value={field.value}
                    onBlur={field.onBlur}
                    onChange={(event) => {
                      field.onChange(parseKind(event.target.value) ?? initialKind);
                    }}
                  >
                    {memoryKinds.map((option) => (
                      <option key={option} value={option}>
                        {memoryKindLabels[option]}
                      </option>
                    ))}
                  </NativeSelect>
                </FormControl>
                <FormDescription>{memoryKindHints[kind]}</FormDescription>
                <FormMessage />
              </FormItem>
            )}
          />
        ) : null}
        <FormField
          control={form.control}
          name="content"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Memory</FormLabel>
              <FormControl>
                <Textarea rows={4} autoComplete="off" {...field} />
              </FormControl>
              <FormDescription className="font-mono">
                {`${String(length)} / ${String(maxLength)} characters`}
              </FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {memoryErrorMessage(failure)}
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
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            {submitLabel}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}
