"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, UploadIcon } from "lucide-react";
import { useState } from "react";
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
import { Form } from "@/components/ui/form";
import { RuntimeAssetFormFields } from "@/features/admin-runtime-assets/components/runtime-asset-form-fields";
import { adminRuntimeAssetErrorMessage } from "@/features/admin-runtime-assets/errors";
import { useUploadRuntimeAsset } from "@/features/admin-runtime-assets/hooks/use-runtime-assets";
import {
  type AssetFormValues,
  emptyAssetFormValues,
  toUploadInput,
  uploadFormSchema,
} from "@/features/admin-runtime-assets/schemas/admin-runtime-assets.schema";

function UploadForm({ onUploaded }: { onUploaded: () => void }) {
  const upload = useUploadRuntimeAsset();
  const [failure, setFailure] = useState<unknown>(null);
  const form = useForm<AssetFormValues>({
    resolver: zodResolver(uploadFormSchema),
    defaultValues: emptyAssetFormValues,
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    try {
      const asset = await upload.mutateAsync(toUploadInput(values));
      toast.success(`Uploaded ${asset.title}. Review it, then enable it.`);
      onUploaded();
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
        <RuntimeAssetFormFields form={form} mode="upload" />
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {adminRuntimeAssetErrorMessage(failure)}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={upload.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={upload.isPending} aria-busy={upload.isPending}>
            {upload.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : (
              <UploadIcon aria-hidden="true" />
            )}
            {upload.isPending ? "Scanning and checking" : "Upload asset"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function UploadRuntimeAssetDialog() {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <UploadIcon aria-hidden="true" /> Upload asset
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Upload a runtime asset</DialogTitle>
          <DialogDescription>
            Only upload assets whose licence allows commercial use in videos without attribution,
            and that show no text, logos, trademarks or real people. Every file is scanned and
            checked, and starts disabled.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <UploadForm
            onUploaded={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
