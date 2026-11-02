"use client";

import { Trash2Icon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { skillErrorMessage } from "@/features/skills/errors";
import { useDeleteSkill } from "@/features/skills/hooks/use-skills";
import { skillsPaths } from "@/features/skills/paths";

export function DeleteSkillButton({ skillId, name }: { skillId: string; name: string }) {
  const remove = useDeleteSkill();
  const router = useRouter();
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
        <Button variant="outline" aria-label={`Delete ${name}`}>
          <Trash2Icon aria-hidden="true" /> Delete
        </Button>
      }
      title={`Delete ${name}?`}
      description="The skill stops being used in new videos. Videos you already made keep their result. It is removed for good after 30 days."
      confirmLabel="Delete skill"
      destructive
      error={failure === null ? null : skillErrorMessage(failure)}
      onConfirm={async () => {
        setFailure(null);
        try {
          await remove.mutateAsync(skillId);
        } catch (error) {
          setFailure(error);
          throw error;
        }
        toast.success(`Deleted ${name}`);
        router.push(skillsPaths.root);
      }}
    />
  );
}
