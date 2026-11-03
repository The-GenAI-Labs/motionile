"use client";

import { Share2Icon } from "lucide-react";
import Link from "next/link";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import {
  FilterPanel,
  optionsFromValues,
  SelectFilter,
  TextFilter,
} from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { Button } from "@/components/ui/button";
import { PublicationStatusBadge } from "@/features/publishing/components/publications/publication-status-badge";
import {
  toPublicationFilters,
  usePublicationFilterState,
} from "@/features/publishing/hooks/use-publication-filters";
import { usePublications } from "@/features/publishing/hooks/use-publications";
import { platformName } from "@/features/publishing/platforms";
import { publicationErrorMessage } from "@/features/publishing/publication-errors";
import {
  formatInZone,
  PUBLICATIONS_PATH,
  publicationStatuses,
  publicationStatusLabels,
} from "@/features/publishing/schemas/publication.schema";
import type { PublicationItem } from "@/features/publishing/types/publication.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatCredits, formatDateTime } from "@/lib/utils/format";

const column = createDataTableColumnHelper<PublicationItem>();

const focusRing =
  "rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

const columns = [
  column.display({
    id: "created",
    header: "Created",
    cell: ({ row }) => {
      const created = formatDateTime(row.original.createdAt);
      return (
        <Link
          href={{ pathname: `${PUBLICATIONS_PATH}/${row.original.id}` }}
          aria-label={`Open the publication from ${created}`}
          className={`font-medium hover:underline ${focusRing}`}
        >
          {created}
        </Link>
      );
    },
  }),
  column.display({
    id: "status",
    header: "Status",
    cell: ({ row }) => <PublicationStatusBadge status={row.original.status} />,
  }),
  column.display({
    id: "platforms",
    header: "Platforms",
    cell: ({ row }) => (
      <span className="text-sm">
        {row.original.platforms.map((platform) => platformName(platform)).join(", ")}
      </span>
    ),
  }),
  column.display({
    id: "progress",
    header: "Published",
    cell: ({ row }) => (
      <span className="font-mono text-sm">
        {`${String(row.original.summary.published)} of ${String(row.original.summary.total)}`}
      </span>
    ),
  }),
  column.display({
    id: "credits",
    header: "Credits charged",
    cell: ({ row }) => (
      <span className="font-mono text-sm">
        {formatCredits(row.original.summary.creditsCharged)}
      </span>
    ),
  }),
  column.display({
    id: "scheduled",
    header: "Scheduled for",
    cell: ({ row }) =>
      row.original.scheduledAt ? (
        <span className="text-sm">
          {formatInZone(row.original.scheduledAt, row.original.timezone)}
        </span>
      ) : (
        <span className="text-muted-foreground">Not scheduled</span>
      ),
  }),
  column.display({
    id: "video",
    header: "Video",
    cell: ({ row }) => (
      <Link
        href={{ pathname: `/jobs/${row.original.jobId}` }}
        className={`text-sm underline underline-offset-4 ${focusRing}`}
      >
        View the video
      </Link>
    ),
  }),
];

export function PublicationsList() {
  const [state, setState] = usePublicationFilterState();
  const filters = toPublicationFilters(state);
  const publications = usePublications(filters);
  const rows = flattenCursorPages(publications.data?.pages);
  const filtered = state.status !== null || state.job.trim() !== "";

  if (!publications.isPending && rows.length === 0 && !filtered && !publications.isError) {
    return (
      <EmptyState
        icon={Share2Icon}
        title="Nothing published yet"
        description="Finish a video in your library, then publish it to your connected accounts. Every publication appears here."
        action={
          <Button asChild>
            <Link href="/library">Go to your library</Link>
          </Button>
        }
      />
    );
  }
  return (
    <div className="space-y-5">
      <FilterPanel
        label="Publication filters"
        onClear={() => {
          void setState(null);
        }}
      >
        <SelectFilter
          id="publication-status"
          label="Status"
          value={state.status ?? ""}
          options={optionsFromValues(publicationStatuses, publicationStatusLabels)}
          onChange={(value) => {
            const next = publicationStatuses.find((status) => status === value) ?? null;
            void setState({ status: next });
          }}
        />
        <TextFilter
          id="publication-job"
          label="Video ID"
          value={state.job}
          onChange={(value) => {
            void setState({ job: value.trim() || null });
          }}
        />
      </FilterPanel>
      <PagedTable
        caption="Publications"
        columns={columns}
        rows={rows}
        getRowId={(publication) => publication.id}
        isPending={publications.isPending}
        errorMessage={publications.isError ? publicationErrorMessage(publications.error) : null}
        onRetry={() => {
          void publications.refetch();
        }}
        emptyState="No publications match these filters."
        hasNextPage={publications.hasNextPage}
        isFetchingNextPage={publications.isFetchingNextPage}
        fetchNextPage={publications.fetchNextPage}
      />
    </div>
  );
}
