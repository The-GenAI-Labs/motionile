"use client";

import { CheckIcon, Trash2Icon, XIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { memoryErrorMessage } from "@/features/memory/errors";
import {
  useApproveMemory,
  useClearMemories,
  useDeleteMemory,
  useRejectMemory,
} from "@/features/memory/hooks/use-memories";
import { memoryLabel } from "@/features/memory/schemas/memory.schema";
import type { Memory } from "@/features/memory/types/memory.types";

export function DeleteMemoryButton({ memory }: { memory: Memory }) {
  const remove = useDeleteMemory();
  const [failure, setFailure] = useState<unknown>(null);
  return (
    <ConfirmDialog
      onOpenChange={(next) => {
        if (next) {
          setFailure(null);
        }
      }}
      trigger={
        <Button
          variant="outline"
          size="sm"
          aria-label={`Delete memory: ${memoryLabel(memory.content)}`}
        >
          <Trash2Icon aria-hidden="true" /> Delete
        </Button>
      }
      title="Delete this memory?"
      description={`Motionile will forget "${memoryLabel(memory.content)}". This cannot be undone.`}
      confirmLabel="Delete memory"
      destructive
      error={failure === null ? null : memoryErrorMessage(failure)}
      onConfirm={async () => {
        setFailure(null);
        try {
          await remove.mutateAsync(memory.id);
        } catch (error) {
          setFailure(error);
          throw error;
        }
        toast.success("Memory deleted");
      }}
    />
  );
}

export function ApproveMemoryButton({ memory }: { memory: Memory }) {
  const approve = useApproveMemory(memory.id);
  return (
    <Button
      size="sm"
      disabled={approve.isPending}
      aria-label={`Approve memory: ${memoryLabel(memory.content)}`}
      onClick={() => {
        approve.mutate(undefined, {
          onSuccess: () => toast.success("Memory approved"),
          onError: (error) => toast.error(memoryErrorMessage(error)),
        });
      }}
    >
      <CheckIcon aria-hidden="true" /> Approve
    </Button>
  );
}

export function RejectMemoryButton({ memory }: { memory: Memory }) {
  const reject = useRejectMemory(memory.id);
  return (
    <Button
      variant="outline"
      size="sm"
      disabled={reject.isPending}
      aria-label={`Reject memory: ${memoryLabel(memory.content)}`}
      onClick={() => {
        reject.mutate(undefined, {
          onSuccess: () => toast.success("Memory rejected"),
          onError: (error) => toast.error(memoryErrorMessage(error)),
        });
      }}
    >
      <XIcon aria-hidden="true" /> Reject
    </Button>
  );
}

interface ClearMemoriesButtonProps {
  disabled: boolean;
}

export function ClearMemoriesButton({ disabled }: ClearMemoriesButtonProps) {
  const clear = useClearMemories();
  const [failure, setFailure] = useState<unknown>(null);
  return (
    <ConfirmDialog
      onOpenChange={(next) => {
        if (next) {
          setFailure(null);
        }
      }}
      trigger={
        <Button variant="outline" disabled={disabled}>
          <Trash2Icon aria-hidden="true" /> Clear all
        </Button>
      }
      title="Clear all memories?"
      description="Every memory is deleted, including suggestions waiting for approval and rejected ones. Motionile starts from scratch. This cannot be undone."
      confirmLabel="Clear all memories"
      destructive
      error={failure === null ? null : memoryErrorMessage(failure)}
      onConfirm={async () => {
        setFailure(null);
        try {
          const result = await clear.mutateAsync(undefined);
          toast.success(`Deleted ${String(result.deleted)} memories`);
        } catch (error) {
          setFailure(error);
          throw error;
        }
      }}
    />
  );
}
