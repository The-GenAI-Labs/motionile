"use client";

import { EyeIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { knowledgeErrorMessage } from "@/features/knowledge/errors";
import { useSourcePreview } from "@/features/knowledge/hooks/use-sources";
import {
  PREVIEW_PAGE_SIZE,
  sourceDisplayName,
} from "@/features/knowledge/schemas/knowledge.schema";
import type { KnowledgeSource } from "@/features/knowledge/types/knowledge.types";

function PreviewBody({ source }: { source: KnowledgeSource }) {
  const [offset, setOffset] = useState(0);
  const preview = useSourcePreview(source.id, offset);
  if (preview.isPending) {
    return <Skeleton role="status" aria-label="Loading the extracted text" className="h-48" />;
  }
  if (preview.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{knowledgeErrorMessage(preview.error)}</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void preview.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  const { items, totalChunks, nextOffset } = preview.data;
  const first = items.length === 0 ? 0 : offset + 1;
  const last = offset + items.length;
  return (
    <div className="space-y-4">
      <ol
        aria-label="Extracted passages"
        className="max-h-[50dvh] space-y-4 overflow-y-auto pr-1 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
        tabIndex={0}
      >
        {items.map((passage) => (
          <li key={passage.position} className="space-y-1 rounded-lg border bg-surface p-3">
            {passage.heading ? <p className="text-sm font-medium">{passage.heading}</p> : null}
            <p className="text-sm whitespace-pre-wrap text-subtle-foreground">{passage.text}</p>
            {passage.flagged ? (
              <p className="text-xs text-muted-foreground">
                This passage contains instruction-like text. Motionile treats it as reference
                material only and ranks it lower.
              </p>
            ) : null}
          </li>
        ))}
      </ol>
      <div className="flex items-center justify-between gap-3">
        <p className="font-mono text-xs text-muted-foreground" aria-live="polite">
          {`Passages ${String(first)} to ${String(last)} of ${String(totalChunks)}`}
        </p>
        <div className="flex gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={offset === 0 || preview.isFetching}
            onClick={() => {
              setOffset(Math.max(0, offset - PREVIEW_PAGE_SIZE));
            }}
          >
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={nextOffset === null || preview.isFetching}
            onClick={() => {
              if (nextOffset !== null) {
                setOffset(nextOffset);
              }
            }}
          >
            Next
          </Button>
        </div>
      </div>
    </div>
  );
}

export function SourcePreviewDialog({ source }: { source: KnowledgeSource }) {
  const [open, setOpen] = useState(false);
  const name = sourceDisplayName(source);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" aria-label={`Preview ${name}`}>
          <EyeIcon aria-hidden="true" /> Preview
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{`Preview of ${name}`}</DialogTitle>
          <DialogDescription>
            The text Motionile extracted, in passages. Passages overlap a little, so this is a
            reading view and not an exact copy of the original.
          </DialogDescription>
        </DialogHeader>
        {open ? <PreviewBody source={source} /> : null}
      </DialogContent>
    </Dialog>
  );
}
