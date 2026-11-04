"use client";

import { BanIcon } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { useCancelPublication } from "@/features/publishing/hooks/use-publication-actions";
import { publicationErrorMessage } from "@/features/publishing/publication-errors";

interface CancelPublicationDialogProps {
  publicationId: string;
  scheduled: boolean;
}

export function CancelPublicationDialog({
  publicationId,
  scheduled,
}: CancelPublicationDialogProps) {
  const cancel = useCancelPublication(publicationId);
  return (
    <ConfirmDialog
      title={scheduled ? "Cancel this scheduled publication?" : "Cancel this draft?"}
      description={
        scheduled
          ? "Nothing will be posted at the scheduled time, and the credits reserved for it are released."
          : "The draft is closed and nothing will be posted."
      }
      confirmLabel="Yes, cancel it"
      cancelLabel="Keep it"
      destructive
      error={cancel.isError ? publicationErrorMessage(cancel.error) : null}
      onConfirm={async () => {
        await cancel.mutateAsync();
      }}
      trigger={
        <Button type="button" variant="outline">
          <BanIcon aria-hidden="true" /> Cancel publication
        </Button>
      }
    />
  );
}
