"use client";

import { History } from "lucide-react";
import { useState } from "react";

import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { studioErrorMessage } from "@/features/studio/errors";
import { useRevisions } from "@/features/studio/hooks/use-history";
import type { StudioRevision } from "@/features/studio/types/studio.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDateTime } from "@/lib/utils/format";

const kindLabels = {
  create: "Created",
  edit: "Edit",
  undo: "Undo",
  redo: "Redo",
  restore: "Restore",
} as const satisfies Record<StudioRevision["kind"], string>;

interface VersionHistoryProps {
  projectId: string;
  currentVersion: number;
  disabled: boolean;
  onRestore: (number: number) => void;
}

const revisionTitle = (revision: StudioRevision): string =>
  revision.summary === "" ? kindLabels[revision.kind] : revision.summary;

export function VersionHistory({
  projectId,
  currentVersion,
  disabled,
  onRestore,
}: VersionHistoryProps) {
  const [open, setOpen] = useState(false);
  const revisions = useRevisions(projectId, open);
  const items = flattenCursorPages(revisions.data?.pages);

  let body;
  if (revisions.isPending) {
    body = <LoadingSpinner label="Loading the version history" showLabel />;
  } else if (revisions.isError) {
    body = (
      <p role="alert" className="text-sm text-destructive">
        {studioErrorMessage(revisions.error)}
      </p>
    );
  } else {
    body = (
      <ol aria-label="Versions" className="max-h-80 space-y-1 overflow-y-auto">
        {items.map((revision) => {
          const current = revision.number === currentVersion;
          return (
            <li
              key={revision.number}
              className="flex items-start justify-between gap-3 rounded-md px-2 py-2 hover:bg-elevated"
            >
              <div className="min-w-0 text-sm">
                <p className="truncate font-medium">{revisionTitle(revision)}</p>
                <p className="text-xs text-muted-foreground">
                  <span className="font-mono">{`v${revision.number.toString()}`}</span>
                  {` · ${revision.author === "agent" ? "Assistant" : "You"} · ${formatDateTime(revision.createdAt)}`}
                </p>
              </div>
              {current ? (
                <span className="shrink-0 text-xs text-subtle-foreground">Current</span>
              ) : (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={disabled}
                  onClick={() => {
                    onRestore(revision.number);
                    setOpen(false);
                  }}
                >
                  Restore
                  <span className="sr-only">{` version ${revision.number.toString()}`}</span>
                </Button>
              )}
            </li>
          );
        })}
      </ol>
    );
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm">
          <History aria-hidden="true" />
          Versions
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80" aria-label="Version history">
        <h2 className="mb-2 text-sm font-medium">Version history</h2>
        {body}
        {revisions.hasNextPage ? (
          <Button
            variant="ghost"
            size="sm"
            className="mt-2 w-full"
            disabled={revisions.isFetchingNextPage}
            onClick={() => {
              void revisions.fetchNextPage();
            }}
          >
            Show older versions
          </Button>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}
