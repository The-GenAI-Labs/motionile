"use client";

import { BookOpenIcon } from "lucide-react";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { PagedTable } from "@/components/shared/paged-table";
import {
  DeleteSourceButton,
  RefreshSourceButton,
} from "@/features/knowledge/components/source-actions";
import { SourcePreviewDialog } from "@/features/knowledge/components/source-preview-dialog";
import { SourceStatusChip } from "@/features/knowledge/components/source-status-chip";
import { knowledgeErrorMessage, sourceFailureMessage } from "@/features/knowledge/errors";
import { useSources } from "@/features/knowledge/hooks/use-sources";
import { formatByteSize, sourceDisplayName } from "@/features/knowledge/schemas/knowledge.schema";
import type { KnowledgeSource } from "@/features/knowledge/types/knowledge.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDate } from "@/lib/utils/format";

const column = createDataTableColumnHelper<KnowledgeSource>();

const columns = [
  column.display({
    id: "source",
    header: "Source",
    cell: ({ row }) => {
      const source = row.original;
      return (
        <div className="flex max-w-lg flex-col gap-1 whitespace-normal">
          <span className="font-medium break-words">{sourceDisplayName(source)}</span>
          {source.kind === "url" && source.title !== null && source.uri !== null ? (
            <span className="text-xs break-all text-muted-foreground">{source.uri}</span>
          ) : null}
          {source.status === "failed" ? (
            <span className="text-sm text-destructive">
              {sourceFailureMessage(source.errorCode, source.error)}
            </span>
          ) : null}
        </div>
      );
    },
  }),
  column.display({
    id: "kind",
    header: "Type",
    cell: ({ row }) => (row.original.kind === "url" ? "Web page" : "Document"),
  }),
  column.display({
    id: "status",
    header: "Status",
    cell: ({ row }) => <SourceStatusChip status={row.original.status} />,
  }),
  column.display({
    id: "size",
    header: "Size",
    cell: ({ row }) => {
      const source = row.original;
      if (source.status !== "ready") {
        return "-";
      }
      return (
        <span className="font-mono text-xs">
          {`${String(source.chunkCount)} passages`}
          {source.byteSize === null ? "" : `, ${formatByteSize(source.byteSize)}`}
        </span>
      );
    },
  }),
  column.display({
    id: "added",
    header: "Added",
    cell: ({ row }) => formatDate(row.original.createdAt),
  }),
  column.display({
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => {
      const source = row.original;
      const refreshable =
        source.kind === "url" && (source.status === "ready" || source.status === "failed");
      return (
        <div className="flex flex-wrap justify-end gap-2">
          {source.status === "ready" ? <SourcePreviewDialog source={source} /> : null}
          {refreshable ? <RefreshSourceButton source={source} /> : null}
          <DeleteSourceButton source={source} />
        </div>
      );
    },
  }),
];

interface SourceTableProps {
  maxSources: number | null;
}

export function SourceTable({ maxSources }: SourceTableProps) {
  const sources = useSources();
  const rows = flattenCursorPages(sources.data?.pages);
  const complete = sources.isSuccess && !sources.hasNextPage;
  const quota =
    maxSources === null
      ? null
      : complete
        ? `You are using ${String(rows.length)} of ${String(maxSources)} sources.`
        : `You can keep up to ${String(maxSources)} sources.`;
  return (
    <section aria-labelledby="sources-heading" className="space-y-4">
      <div className="space-y-1">
        <h2 id="sources-heading" className="text-xl font-semibold">
          Your sources
        </h2>
        {quota === null ? null : <p className="text-sm text-subtle-foreground">{quota}</p>}
      </div>
      <PagedTable
        caption="Knowledge sources"
        columns={columns}
        rows={rows}
        getRowId={(source) => source.id}
        isPending={sources.isPending}
        errorMessage={sources.isError ? knowledgeErrorMessage(sources.error) : null}
        onRetry={() => {
          void sources.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={BookOpenIcon}
            title="No sources yet"
            description="Add a web page or upload a document above, then choose it when you create a video so the explainer is grounded in your material."
          />
        }
        hasNextPage={sources.hasNextPage}
        isFetchingNextPage={sources.isFetchingNextPage}
        fetchNextPage={sources.fetchNextPage}
      />
    </section>
  );
}
