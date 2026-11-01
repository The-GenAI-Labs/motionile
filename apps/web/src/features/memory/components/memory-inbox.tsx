"use client";

import { InboxIcon } from "lucide-react";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import {
  ApproveMemoryButton,
  RejectMemoryButton,
} from "@/features/memory/components/memory-actions";
import { EditAndApproveDialog } from "@/features/memory/components/memory-dialogs";
import { memoryErrorMessage } from "@/features/memory/errors";
import { useMemories } from "@/features/memory/hooks/use-memories";
import { memoryKindLabels, memorySourceLabels } from "@/features/memory/schemas/memory.schema";
import type { Memory } from "@/features/memory/types/memory.types";
import { flattenCursorPages } from "@/lib/api/pagination";

const column = createDataTableColumnHelper<Memory>();

const inboxColumns = (maxLength: number) => [
  column.display({
    id: "suggestion",
    header: "Suggestion",
    cell: ({ row }) => (
      <div className="flex max-w-xl flex-col gap-1 whitespace-normal">
        <span>{row.original.content}</span>
        <span className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <Badge variant="outline">{memoryKindLabels[row.original.kind]}</Badge>
          {memorySourceLabels[row.original.source]}
        </span>
      </div>
    ),
  }),
  column.display({
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <div className="flex flex-wrap justify-end gap-2">
        <ApproveMemoryButton memory={row.original} />
        <EditAndApproveDialog memory={row.original} maxLength={maxLength} />
        <RejectMemoryButton memory={row.original} />
      </div>
    ),
  }),
];

export function MemoryInbox({ maxLength }: { maxLength: number }) {
  const proposals = useMemories({ status: "proposed" });
  return (
    <section aria-labelledby="memory-inbox-heading" className="space-y-4">
      <div className="space-y-1">
        <h2 id="memory-inbox-heading" className="text-xl font-semibold">
          Suggestions
        </h2>
        <p className="text-sm text-subtle-foreground">
          After a video finishes, Motionile may suggest things worth remembering. Nothing here is
          used until you approve it.
        </p>
      </div>
      <PagedTable
        caption="Memory suggestions"
        columns={inboxColumns(maxLength)}
        rows={flattenCursorPages(proposals.data?.pages)}
        getRowId={(memory) => memory.id}
        isPending={proposals.isPending}
        errorMessage={proposals.isError ? memoryErrorMessage(proposals.error) : null}
        onRetry={() => {
          void proposals.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={InboxIcon}
            title="No suggestions waiting"
            description="You are all caught up. New suggestions appear here after your videos finish."
          />
        }
        hasNextPage={proposals.hasNextPage}
        isFetchingNextPage={proposals.isFetchingNextPage}
        fetchNextPage={proposals.fetchNextPage}
      />
    </section>
  );
}
