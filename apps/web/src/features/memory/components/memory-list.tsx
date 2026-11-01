"use client";

import { BrainIcon } from "lucide-react";
import { useState } from "react";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { FilterPanel, SelectFilter } from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import {
  ClearMemoriesButton,
  DeleteMemoryButton,
} from "@/features/memory/components/memory-actions";
import { AddMemoryDialog, EditMemoryDialog } from "@/features/memory/components/memory-dialogs";
import { memoryErrorMessage } from "@/features/memory/errors";
import { useMemories } from "@/features/memory/hooks/use-memories";
import {
  listedMemoryStatuses,
  memoryKindLabels,
  memoryKinds,
  memorySourceLabels,
  memoryStatusLabels,
  parseKind,
  parseStatus,
} from "@/features/memory/schemas/memory.schema";
import type { Memory, MemoryKind, MemoryStatus } from "@/features/memory/types/memory.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDate } from "@/lib/utils/format";

const column = createDataTableColumnHelper<Memory>();

const listColumns = (maxLength: number) => [
  column.display({
    id: "memory",
    header: "Memory",
    cell: ({ row }) => (
      <div className="flex max-w-xl flex-col gap-1 whitespace-normal">
        <span>{row.original.content}</span>
        <span className="text-xs text-muted-foreground">
          {memorySourceLabels[row.original.source]}
        </span>
      </div>
    ),
  }),
  column.display({
    id: "kind",
    header: "Type",
    cell: ({ row }) => <Badge variant="outline">{memoryKindLabels[row.original.kind]}</Badge>,
  }),
  column.display({
    id: "status",
    header: "Status",
    cell: ({ row }) => (
      <Badge variant={row.original.status === "active" ? "success" : "outline"}>
        {memoryStatusLabels[row.original.status]}
      </Badge>
    ),
  }),
  column.display({
    id: "lastUsed",
    header: "Last used",
    cell: ({ row }) =>
      row.original.lastUsedAt ? formatDate(row.original.lastUsedAt) : "Not used yet",
  }),
  column.display({
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <div className="flex justify-end gap-2">
        {row.original.status === "active" ? (
          <EditMemoryDialog memory={row.original} maxLength={maxLength} />
        ) : null}
        <DeleteMemoryButton memory={row.original} />
      </div>
    ),
  }),
];

const kindOptions = memoryKinds.map((value) => ({ value, label: memoryKindLabels[value] }));

export function MemoryList({ maxLength }: { maxLength: number }) {
  const [kind, setKind] = useState<MemoryKind | undefined>(undefined);
  const [status, setStatus] = useState<MemoryStatus>("active");
  const memories = useMemories({ status, ...(kind === undefined ? {} : { kind }) });
  const rows = flattenCursorPages(memories.data?.pages);
  const filtered = kind !== undefined || status !== "active";
  return (
    <section aria-labelledby="memory-list-heading" className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h2 id="memory-list-heading" className="text-xl font-semibold">
            Your memories
          </h2>
          <p className="text-sm text-subtle-foreground">
            Short statements Motionile can use to tailor your videos.
          </p>
        </div>
        <div className="flex gap-2">
          <ClearMemoriesButton disabled={memories.isPending} />
          <AddMemoryDialog maxLength={maxLength} />
        </div>
      </div>
      <FilterPanel
        label="Memory filters"
        onClear={() => {
          setKind(undefined);
          setStatus("active");
        }}
      >
        <div className="space-y-1">
          <Label htmlFor="memory-status">Status</Label>
          <NativeSelect
            id="memory-status"
            value={status}
            onChange={(event) => {
              setStatus(parseStatus(event.target.value) ?? "active");
            }}
          >
            {listedMemoryStatuses.map((value) => (
              <option key={value} value={value}>
                {memoryStatusLabels[value]}
              </option>
            ))}
          </NativeSelect>
        </div>
        <SelectFilter
          id="memory-kind"
          label="Type"
          value={kind ?? ""}
          options={kindOptions}
          onChange={(value) => {
            setKind(parseKind(value));
          }}
        />
      </FilterPanel>
      <PagedTable
        caption="Memories"
        columns={listColumns(maxLength)}
        rows={rows}
        getRowId={(memory) => memory.id}
        isPending={memories.isPending}
        errorMessage={memories.isError ? memoryErrorMessage(memories.error) : null}
        onRetry={() => {
          void memories.refetch();
        }}
        emptyState={
          filtered ? (
            "No memories match these filters."
          ) : (
            <EmptyState
              headingLevel={3}
              icon={BrainIcon}
              title="No memories yet"
              description="Add something Motionile should know about you, such as how you like explanations paced, or approve the suggestions that appear after your videos."
            />
          )
        }
        hasNextPage={memories.hasNextPage}
        isFetchingNextPage={memories.isFetchingNextPage}
        fetchNextPage={memories.fetchNextPage}
      />
    </section>
  );
}
