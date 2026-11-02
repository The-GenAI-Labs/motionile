"use client";

import { PencilIcon, PlusIcon } from "lucide-react";
import { type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { MemoryForm } from "@/features/memory/components/memory-form";
import {
  useApproveMemory,
  useCreateMemory,
  useUpdateMemory,
} from "@/features/memory/hooks/use-memories";
import { memoryLabel } from "@/features/memory/schemas/memory.schema";
import type { Memory } from "@/features/memory/types/memory.types";

interface DialogShellProps {
  title: string;
  description: string;
  trigger: ReactNode;
  children: (close: () => void) => ReactNode;
}

function DialogShell({ title, description, trigger, children }: DialogShellProps) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {open
          ? children(() => {
              setOpen(false);
            })
          : null}
      </DialogContent>
    </Dialog>
  );
}

export function AddMemoryDialog({ maxLength }: { maxLength: number }) {
  const create = useCreateMemory();
  return (
    <DialogShell
      title="Add a memory"
      description="Write one short statement. Motionile uses it in your future videos as soon as you save it."
      trigger={
        <Button>
          <PlusIcon aria-hidden="true" /> Add memory
        </Button>
      }
    >
      {(close) => (
        <MemoryForm
          maxLength={maxLength}
          initialContent=""
          initialKind="preference"
          showKind
          submitLabel="Save memory"
          onSubmit={async (values) => {
            await create.mutateAsync(values);
            toast.success("Memory saved");
            close();
          }}
        />
      )}
    </DialogShell>
  );
}

export function EditMemoryDialog({ memory, maxLength }: { memory: Memory; maxLength: number }) {
  const update = useUpdateMemory(memory.id);
  return (
    <DialogShell
      title="Edit memory"
      description="Changing the text replaces what Motionile remembers."
      trigger={
        <Button
          variant="outline"
          size="sm"
          aria-label={`Edit memory: ${memoryLabel(memory.content)}`}
        >
          <PencilIcon aria-hidden="true" /> Edit
        </Button>
      }
    >
      {(close) => (
        <MemoryForm
          maxLength={maxLength}
          initialContent={memory.content}
          initialKind={memory.kind}
          showKind
          submitLabel="Save changes"
          onSubmit={async (values) => {
            await update.mutateAsync({
              ...(values.content === memory.content ? {} : { content: values.content }),
              ...(values.kind === memory.kind ? {} : { kind: values.kind }),
            });
            toast.success("Memory updated");
            close();
          }}
        />
      )}
    </DialogShell>
  );
}

export function EditAndApproveDialog({ memory, maxLength }: { memory: Memory; maxLength: number }) {
  const approve = useApproveMemory(memory.id);
  return (
    <DialogShell
      title="Edit and approve"
      description="Adjust the wording. Once you approve it, Motionile can use it in your videos."
      trigger={
        <Button
          variant="outline"
          size="sm"
          aria-label={`Edit and approve: ${memoryLabel(memory.content)}`}
        >
          <PencilIcon aria-hidden="true" /> Edit and approve
        </Button>
      }
    >
      {(close) => (
        <MemoryForm
          maxLength={maxLength}
          initialContent={memory.content}
          initialKind={memory.kind}
          showKind={false}
          submitLabel="Approve memory"
          onSubmit={async (values) => {
            await approve.mutateAsync(
              values.content === memory.content ? undefined : values.content,
            );
            toast.success("Memory approved");
            close();
          }}
        />
      )}
    </DialogShell>
  );
}
