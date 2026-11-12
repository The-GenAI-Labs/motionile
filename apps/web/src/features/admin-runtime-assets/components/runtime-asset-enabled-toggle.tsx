"use client";

import { CircleCheckIcon, CircleOffIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { adminRuntimeAssetErrorMessage } from "@/features/admin-runtime-assets/errors";
import { useSetRuntimeAssetEnabled } from "@/features/admin-runtime-assets/hooks/use-runtime-assets";
import type { RuntimeAsset } from "@/features/admin-runtime-assets/types/admin-runtime-assets.types";

export function RuntimeAssetEnabledToggle({ asset }: { asset: RuntimeAsset }) {
  const mutation = useSetRuntimeAssetEnabled(asset.id);
  const [open, setOpen] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
  const disabling = asset.enabled;
  const verb = disabling ? "Disable" : "Enable";
  const Icon = disabling ? CircleOffIcon : CircleCheckIcon;
  if (!disabling && asset.attributionRequired) {
    return (
      <Button
        variant="outline"
        size="sm"
        disabled
        aria-label={`${asset.title} requires attribution and cannot be enabled`}
        title="Requires attribution"
      >
        <CircleCheckIcon aria-hidden="true" /> Enable
      </Button>
    );
  }
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) {
          setFailure(null);
        }
      }}
      trigger={
        <Button variant="outline" size="sm" aria-label={`${verb} ${asset.title}`}>
          <Icon aria-hidden="true" /> {verb}
        </Button>
      }
      title={`${verb} this asset?`}
      description={
        disabling
          ? `${asset.title} stops being offered to scene generation and new renders. Finished videos are unaffected.`
          : `${asset.title} is offered to scene generation and can be used in new renders.`
      }
      confirmLabel={verb}
      destructive={disabling}
      error={failure === null ? null : adminRuntimeAssetErrorMessage(failure)}
      onConfirm={async () => {
        setFailure(null);
        try {
          await mutation.mutateAsync(disabling ? "disable" : "enable");
        } catch (error) {
          setFailure(error);
          throw error;
        }
        toast.success(`${asset.title} is now ${disabling ? "disabled" : "enabled"}`);
      }}
    />
  );
}
