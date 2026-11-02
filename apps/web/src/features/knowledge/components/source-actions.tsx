"use client";

import { RefreshCwIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { knowledgeErrorMessage } from "@/features/knowledge/errors";
import { useDeleteSource, useRefreshSource } from "@/features/knowledge/hooks/use-sources";
import { sourceDisplayName } from "@/features/knowledge/schemas/knowledge.schema";
import type { KnowledgeSource } from "@/features/knowledge/types/knowledge.types";

export function RefreshSourceButton({ source }: { source: KnowledgeSource }) {
  const refresh = useRefreshSource();
  return (
    <Button
      variant="outline"
      size="sm"
      disabled={refresh.isPending}
      aria-label={`Refresh ${sourceDisplayName(source)}`}
      onClick={() => {
        refresh.mutate(source.id, {
          onSuccess: () => toast.success("Refreshing the page"),
          onError: (error) => toast.error(knowledgeErrorMessage(error)),
        });
      }}
    >
      <RefreshCwIcon aria-hidden="true" /> Refresh
    </Button>
  );
}

export function DeleteSourceButton({ source }: { source: KnowledgeSource }) {
  const remove = useDeleteSource();
  const [failure, setFailure] = useState<unknown>(null);
  const name = sourceDisplayName(source);
  return (
    <ConfirmDialog
      onOpenChange={(next) => {
        if (next) {
          setFailure(null);
        }
      }}
      trigger={
        <Button variant="outline" size="sm" aria-label={`Delete ${name}`}>
          <Trash2Icon aria-hidden="true" /> Delete
        </Button>
      }
      title="Delete this source?"
      description={`${name} and its extracted passages are removed. Videos you already made keep the sources they cited. This cannot be undone.`}
      confirmLabel="Delete source"
      destructive
      error={failure === null ? null : knowledgeErrorMessage(failure)}
      onConfirm={async () => {
        setFailure(null);
        try {
          await remove.mutateAsync(source.id);
        } catch (error) {
          setFailure(error);
          throw error;
        }
        toast.success("Source deleted");
      }}
    />
  );
}
