"use client";

import { UnplugIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { publishingErrorMessage } from "@/features/publishing/errors";
import { useDisconnectAccount } from "@/features/publishing/hooks/use-accounts";
import { platformName } from "@/features/publishing/platforms";
import type { PublishingAccount } from "@/features/publishing/types/publishing.types";

export const accountLabel = (account: PublishingAccount): string =>
  `${platformName(account.platform)} ${account.handle ?? account.displayName ?? "account"}`;

export function DisconnectAccountButton({ account }: { account: PublishingAccount }) {
  const disconnect = useDisconnectAccount();
  const [failure, setFailure] = useState<unknown>(null);
  const label = accountLabel(account);
  return (
    <ConfirmDialog
      onOpenChange={(next) => {
        if (next) {
          setFailure(null);
        }
      }}
      trigger={
        <Button variant="outline" size="sm" aria-label={`Disconnect ${label}`}>
          <UnplugIcon aria-hidden="true" /> Disconnect
        </Button>
      }
      title={`Disconnect ${label}?`}
      description={`Motionile will remove its access on ${platformName(account.platform)} where the platform allows it and delete the access it stored. Posts already published stay where they are, and your publishing history is kept.`}
      confirmLabel="Disconnect"
      destructive
      error={failure === null ? null : publishingErrorMessage(failure)}
      onConfirm={async () => {
        setFailure(null);
        try {
          await disconnect.mutateAsync(account.id);
        } catch (error) {
          setFailure(error);
          throw error;
        }
        toast.success(`${label} disconnected`);
      }}
    />
  );
}
