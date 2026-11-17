"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Upload } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

import { buttonVariants } from "@/components/ui/button-variants";
import { studioErrorMessage } from "@/features/studio/errors";
import { useUploadAsset } from "@/features/studio/hooks/use-studio-assets";
import {
  formatMegabytes,
  formatMinutes,
  UPLOAD_ACCEPT,
  UPLOAD_FORMAT_LABEL,
  uploadFormSchema,
  type UploadFormValues,
} from "@/features/studio/schemas/studio.schema";
import { cn } from "@/lib/utils/cn";

interface UploadFootageProps {
  projectId: string;
  maxBytes: number;
  maxSeconds: number;
  maxPerDay: number | null;
  autoFocus: boolean;
}

export function UploadFootage({
  projectId,
  maxBytes,
  maxSeconds,
  maxPerDay,
  autoFocus,
}: UploadFootageProps) {
  const { mutation, progress } = useUploadAsset(projectId);
  const [failure, setFailure] = useState<string | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const form = useForm<UploadFormValues>({ resolver: zodResolver(uploadFormSchema(maxBytes)) });
  const problem = form.formState.errors.file?.message;

  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      await mutation.mutateAsync(values.file);
      toast.success(`${values.file.name} uploaded. Motionile is preparing it for editing.`);
    } catch (error) {
      setFailure(studioErrorMessage(error));
    } finally {
      form.reset();
      setInputKey((key) => key + 1);
    }
  });

  const percent =
    progress === null || progress.total === 0
      ? null
      : Math.min(100, Math.round((progress.loaded / progress.total) * 100));
  const message = problem ?? failure;

  return (
    <form
      noValidate
      aria-label="Upload footage"
      className="space-y-2"
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <label
        htmlFor="studio-upload"
        className={cn(
          buttonVariants({ variant: "outline", size: "sm" }),
          "w-full cursor-pointer focus-within:ring-[3px] focus-within:ring-ring",
          mutation.isPending && "pointer-events-none opacity-50",
        )}
      >
        <Upload aria-hidden="true" />
        Upload footage
        <input
          key={inputKey}
          id="studio-upload"
          type="file"
          accept={UPLOAD_ACCEPT}
          className="sr-only"
          autoFocus={autoFocus}
          disabled={mutation.isPending}
          aria-describedby="studio-upload-limits"
          aria-invalid={message === null ? undefined : true}
          onChange={(event) => {
            const file = event.currentTarget.files?.[0];
            if (file === undefined) {
              return;
            }
            form.setValue("file", file, { shouldValidate: false });
            void submit();
          }}
        />
      </label>
      <p id="studio-upload-limits" className="text-xs text-muted-foreground">
        {`${UPLOAD_FORMAT_LABEL}. Up to ${formatMegabytes(maxBytes)} and ${formatMinutes(maxSeconds)} per file.`}
        {maxPerDay === null
          ? null
          : ` You can add ${maxPerDay.toString()} media items a day, uploads and imports together.`}
      </p>
      {percent === null ? null : (
        <div className="space-y-1">
          <div
            role="progressbar"
            aria-label="Upload progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
            className="h-1.5 overflow-hidden rounded-full bg-elevated"
          >
            <div className="h-full bg-primary" style={{ width: `${percent.toString()}%` }} />
          </div>
          <p aria-live="polite" className="font-mono text-xs text-muted-foreground">
            {`Uploading ${percent.toString()}%`}
          </p>
        </div>
      )}
      {message === null ? null : (
        <p role="alert" className="text-xs text-destructive">
          {message}
        </p>
      )}
    </form>
  );
}
