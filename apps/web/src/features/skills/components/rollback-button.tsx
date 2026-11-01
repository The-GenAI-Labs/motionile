"use client";

import { RotateCcwIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { skillErrorMessage } from "@/features/skills/errors";
import { useRollbackSkill } from "@/features/skills/hooks/use-skills";

interface RollbackButtonProps {
  skillId: string;
  version: number;
}

export function RollbackButton({ skillId, version }: RollbackButtonProps) {
  const rollback = useRollbackSkill(skillId);
  const [open, setOpen] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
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
        <Button variant="outline" size="sm" aria-label={`Roll back to version ${String(version)}`}>
          <RotateCcwIcon aria-hidden="true" /> Roll back
        </Button>
      }
      title={`Roll back to version ${String(version)}?`}
      description="This version becomes the one your videos use. No content is created or changed, and newer versions stay in the history."
      confirmLabel="Roll back"
      error={failure === null ? null : skillErrorMessage(failure)}
      onConfirm={async () => {
        setFailure(null);
        try {
          await rollback.mutateAsync(version);
        } catch (error) {
          setFailure(error);
          throw error;
        }
        toast.success(`Version ${String(version)} is now current`);
      }}
    />
  );
}
