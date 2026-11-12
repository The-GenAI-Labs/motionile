"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2Icon, PencilIcon } from "lucide-react";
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
import {
  adminRuntimeAssetErrorMessage,
  adminRuntimeAssetGuidance,
} from "@/features/admin-runtime-assets/errors";
import { useUpdateRuntimeAsset } from "@/features/admin-runtime-assets/hooks/use-runtime-assets";
import {
  assetFormSchema,
  type AssetFormValues,
  assetFormValues,
  hasUpdateChanges,
  toUpdateInput,
} from "@/features/admin-runtime-assets/schemas/admin-runtime-assets.schema";
import type { RuntimeAsset } from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";

function EditForm({ asset, onSaved }: { asset: RuntimeAsset; onSaved: () => void }) {
  const update = useUpdateRuntimeAsset(asset.id);
  const [failure, setFailure] = useState<unknown>(null);
  const [unchanged, setUnchanged] = useState(false);
  const form = useForm<AssetFormValues>({
    resolver: zodResolver(assetFormSchema),
    defaultValues: assetFormValues(asset),
  });
  const submit = form.handleSubmit(async (values) => {
    setFailure(null);
    const changes = toUpdateInput(values, asset);
    setUnchanged(!hasUpdateChanges(changes));
    if (!hasUpdateChanges(changes)) {
      return;
    }
    try {
      await update.mutateAsync(changes);
      toast.success(`Saved ${values.title}`);
      onSaved();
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
        <RuntimeAssetFormFields form={form} mode="edit" />
        {unchanged ? (
          <p role="alert" className="text-sm text-destructive">
            {adminRuntimeAssetGuidance["runtime_asset_update_empty"]}
          </p>
        ) : null}
        {failure === null ? null : (
          <p role="alert" className="text-sm text-destructive">
            {adminRuntimeAssetErrorMessage(failure)}
          </p>
        )}
        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={update.isPending}>
              Cancel
            </Button>
          </DialogClose>
          <Button type="submit" disabled={update.isPending} aria-busy={update.isPending}>
            {update.isPending ? (
              <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
            ) : null}
            Save changes
          </Button>
        </DialogFooter>
      </form>
    </Form>
  );
}

export function EditRuntimeAssetDialog({ asset }: { asset: RuntimeAsset }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" aria-label={`Edit ${asset.title}`}>
          <PencilIcon aria-hidden="true" /> Edit
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Edit runtime asset</DialogTitle>
          <DialogDescription>
            Change the description, tags and licence record of {asset.title}. The slug and the file
            cannot change; upload a new asset instead.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <EditForm
            asset={asset}
            onSaved={() => {
              setOpen(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
