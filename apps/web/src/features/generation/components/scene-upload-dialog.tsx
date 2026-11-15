"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, UploadIcon } from "lucide-react";
import { useId } from "react";
import { Controller, useForm } from "react-hook-form";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useUploadSceneImage } from "@/features/generation/hooks/use-scene-media";
import {
  createSceneUploadFormSchema,
  SCENE_UPLOAD_TYPES,
  sceneMediaErrorMessage,
  type SceneUploadFormValues,
  uploadSizeLabel,
} from "@/features/generation/schemas/scene-media.schema";
import type { SceneUpload } from "@/features/generation/types/generation.types";

interface SceneUploadDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sceneNumber: number;
  maxBytes: number;
  onUploaded: (upload: SceneUpload) => void;
}

export function SceneUploadDialog({
  open,
  onOpenChange,
  sceneNumber,
  maxBytes,
  onUploaded,
}: SceneUploadDialogProps) {
  const upload = useUploadSceneImage();
  const fileId = useId();
  const attestId = useId();
  const form = useForm<SceneUploadFormValues>({
    resolver: zodResolver(createSceneUploadFormSchema(maxBytes)),
    defaultValues: { file: null, rightsAttested: false },
  });
  const { control, formState, register } = form;

  const close = (next: boolean) => {
    if (!next) {
      form.reset();
      upload.reset();
    }
    onOpenChange(next);
  };

  const submit = form.handleSubmit(async (values) => {
    if (values.file === null) {
      return;
    }
    try {
      const stored = await upload.mutateAsync({
        file: values.file,
        rightsAttested: values.rightsAttested,
      });
      onUploaded(stored);
      close(false);
    } catch {
      return;
    }
  });

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{`Upload an image for scene ${String(sceneNumber)}`}</DialogTitle>
          <DialogDescription>
            {`PNG, JPEG or WebP, up to ${uploadSizeLabel(maxBytes)}.`} Every upload is scanned for
            malware and checked for unsafe content before it can be used.
          </DialogDescription>
        </DialogHeader>
        <form
          noValidate
          aria-label="Upload a scene image"
          className="space-y-4"
          onSubmit={(event) => {
            event.stopPropagation();
            void submit(event);
          }}
        >
          <Controller
            control={control}
            name="file"
            render={({ field }) => (
              <div className="space-y-2">
                <Label htmlFor={fileId}>Image file</Label>
                <Input
                  id={fileId}
                  type="file"
                  accept={SCENE_UPLOAD_TYPES.join(",")}
                  aria-invalid={formState.errors.file !== undefined}
                  onChange={(event) => {
                    field.onChange(event.target.files?.[0] ?? null);
                  }}
                />
                {formState.errors.file?.message ? (
                  <p role="alert" className="text-sm text-destructive">
                    {formState.errors.file.message}
                  </p>
                ) : null}
              </div>
            )}
          />
          <div className="flex items-start gap-3">
            <input
              id={attestId}
              type="checkbox"
              className="mt-1 size-4 accent-primary"
              aria-invalid={formState.errors.rightsAttested !== undefined}
              {...register("rightsAttested")}
            />
            <div className="space-y-1">
              <Label htmlFor={attestId} className="font-normal">
                I own this image or have permission to use it in my videos, including for commercial
                use.
              </Label>
              {formState.errors.rightsAttested?.message ? (
                <p role="alert" className="text-sm text-destructive">
                  {formState.errors.rightsAttested.message}
                </p>
              ) : null}
            </div>
          </div>
          {upload.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {sceneMediaErrorMessage(upload.error)}
            </p>
          ) : null}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                close(false);
              }}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={upload.isPending} aria-busy={upload.isPending}>
              {upload.isPending ? (
                <Loader2Icon
                  aria-hidden="true"
                  className="animate-spin motion-reduce:animate-none"
                />
              ) : (
                <UploadIcon aria-hidden="true" />
              )}
              Upload image
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
