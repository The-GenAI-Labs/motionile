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
import { knowledgeErrorMessage } from "@/features/knowledge/errors";
import { useKnowledgeLimits } from "@/features/knowledge/hooks/use-knowledge-limits";
import { useUploadSource } from "@/features/knowledge/hooks/use-sources";
import {
  DOCUMENT_ACCEPT,
  DOCUMENT_FORMAT_LABEL,
  formatByteSize,
  MAX_TITLE_LENGTH,
  uploadFormSchema,
  type UploadFormValues,
} from "@/features/knowledge/schemas/knowledge.schema";

export function UploadForm() {
  const { maxUploadBytes } = useKnowledgeLimits();
  const { upload, isUploading, progress } = useUploadSource();
  const [failure, setFailure] = useState<unknown>(null);
  const [inputKey, setInputKey] = useState(0);
  const form = useForm<UploadFormValues>({
    resolver: zodResolver(uploadFormSchema(maxUploadBytes)),
    defaultValues: { title: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await upload({ file: values.file, ...(values.title ? { title: values.title } : {}) });
      toast.success("Document uploaded. Motionile is reading it now.");
      form.reset({ title: "" });
      setInputKey((key) => key + 1);
    } catch (error) {
      setFailure(error);
    }
  });
  const limitText = maxUploadBytes === null ? "" : ` Up to ${formatByteSize(maxUploadBytes)} each.`;
  return (
    <Form {...form}>
      <form
        noValidate
        aria-label="Upload a document"
        className="space-y-4"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <FormField
          control={form.control}
          name="file"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Document</FormLabel>
              <FormControl>
                <Input
                  key={inputKey}
                  type="file"
                  accept={DOCUMENT_ACCEPT}
                  name={field.name}
                  ref={field.ref}
                  disabled={isUploading}
                  onBlur={field.onBlur}
                  onChange={(event) => {
                    field.onChange(event.target.files?.[0]);
                  }}
                />
              </FormControl>
              <FormDescription>{`${DOCUMENT_FORMAT_LABEL}.${limitText}`}</FormDescription>
              <FormMessage />
            </FormItem>
          )}
        />
        <FormField
          control={form.control}
          name="title"
          render={({ field }) => (
            <FormItem>
              <FormLabel>Title (optional)</FormLabel>
              <FormControl>
                <Input
                  autoComplete="off"
                  maxLength={MAX_TITLE_LENGTH}
                  disabled={isUploading}
                  {...field}
                />
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        {progress === null ? null : (
          <div className="space-y-1">
            <label htmlFor="upload-progress" className="text-sm text-subtle-foreground">
              Uploading
            </label>
            <progress
              id="upload-progress"
              className="block h-2 w-full overflow-hidden rounded-full accent-primary"
              max={100}
              value={progress}
            />
            <p className="font-mono text-xs text-muted-foreground">{`${String(progress)}%`}</p>
          </div>
        )}
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {knowledgeErrorMessage(failure)}
          </p>
        )}
        <Button type="submit" disabled={isUploading} aria-busy={isUploading}>
          {isUploading ? (
            <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
          ) : null}
          Upload document
        </Button>
      </form>
    </Form>
  );
}
