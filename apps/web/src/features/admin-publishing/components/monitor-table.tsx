"use client";

import { zPlatform, zPublicationStatus } from "@motionile/api-contract";
import Link from "next/link";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import {
  type FilterOption,
  FilterPanel,
  optionsFromValues,
  SelectFilter,
  TextFilter,
} from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { adminPublishingErrorMessage } from "@/features/admin-publishing/errors";
import { useMonitoredPublications } from "@/features/admin-publishing/hooks/use-admin-publishing";
import {
  toMonitorFilters,
  useMonitorFilterState,
} from "@/features/admin-publishing/hooks/use-monitor-filters";
import { adminPublishingPaths } from "@/features/admin-publishing/paths";
import {
  monitorProblemLabels,
  monitorProblems,
} from "@/features/admin-publishing/schemas/admin-publishing.schema";
import type { MonitoredPublication } from "@/features/admin-publishing/types/admin-publishing.types";
import { PublicationStatusBadge } from "@/features/publishing/components/publications/publication-status-badge";
import { platformName } from "@/features/publishing/platforms";
import { publicationStatusLabels } from "@/features/publishing/schemas/publication.schema";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatCredits, formatDateTime } from "@/lib/utils/format";

const column = createDataTableColumnHelper<MonitoredPublication>();

const focusRing =
  "rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

const columns = [
  column.display({
    id: "created",
    header: "Created",
    cell: ({ row }) => {
      const created = formatDateTime(row.original.createdAt);
      return (
        <div className="flex flex-col">
          <Link
            href={{ pathname: adminPublishingPaths.publication(row.original.id) }}
            aria-label={`Inspect the publication from ${created}`}
            className={`font-medium hover:underline ${focusRing}`}
          >
            {created}
          </Link>
          <span className="font-mono text-xs text-muted-foreground">
            {row.original.id.slice(0, 8)}
          </span>
        </div>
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
    id: "outcome",
    header: "Posts",
    cell: ({ row }) => {
      const { summary } = row.original;
      return (
        <div className="flex flex-col font-mono text-xs">
          <span>{`${String(summary.published)} of ${String(summary.total)} published`}</span>
          {summary.failed > 0 ? (
            <span className="text-destructive">{`${String(summary.failed)} failed`}</span>
          ) : null}
          {summary.unknown > 0 ? (
            <span className="text-destructive">{`${String(summary.unknown)} unknown`}</span>
          ) : null}
        </div>
      );
    },
  }),
  column.display({
    id: "credits",
    header: "Credits (reserved / charged)",
    cell: ({ row }) => (
      <span className="font-mono text-sm">
        {`${formatCredits(row.original.summary.creditsReserved)} / ${formatCredits(row.original.summary.creditsCharged)}`}
      </span>
    ),
  }),
  column.display({
    id: "user",
    header: "User",
    cell: ({ row }) => (
      <Link
        href={{ pathname: adminPublishingPaths.user(row.original.userId) }}
        className={`font-mono text-xs hover:underline ${focusRing}`}
      >
        {row.original.userId.slice(0, 8)}
      </Link>
    ),
  }),
];

const problemOptions: readonly FilterOption[] = monitorProblems.map((problem) => ({
  value: problem,
  label: monitorProblemLabels[problem],
}));

export function MonitorTable() {
  const [state, setState] = useMonitorFilterState();
  const publications = useMonitoredPublications(toMonitorFilters(state));
  return (
    <div className="space-y-5">
      <FilterPanel
        label="Publication filters"
        onClear={() => {
          void setState(null);
        }}
      >
        <SelectFilter
          id="monitor-problem"
          label="Problem"
          value={state.problem ?? ""}
          options={problemOptions}
          onChange={(value) => {
            const problem = monitorProblems.find((item) => item === value) ?? null;
            void setState({ problem });
          }}
        />
        <SelectFilter
          id="monitor-status"
          label="Status"
          value={state.status ?? ""}
          options={optionsFromValues(zPublicationStatus.options, publicationStatusLabels)}
          onChange={(value) => {
            const status = zPublicationStatus.safeParse(value);
            void setState({ status: status.success ? status.data : null });
          }}
        />
        <SelectFilter
          id="monitor-platform"
          label="Platform"
          value={state.platform ?? ""}
          options={zPlatform.options.map((platform) => ({
            value: platform,
            label: platformName(platform),
          }))}
          onChange={(value) => {
            const platform = zPlatform.safeParse(value);
            void setState({ platform: platform.success ? platform.data : null });
          }}
        />
        <TextFilter
          id="monitor-user"
          label="User ID"
          value={state.user}
          onChange={(value) => {
            void setState({ user: value.trim() || null });
          }}
        />
      </FilterPanel>
      <PagedTable
        caption="Publications"
        columns={columns}
        rows={flattenCursorPages(publications.data?.pages)}
        getRowId={(publication) => publication.id}
        isPending={publications.isPending}
        errorMessage={publications.isError ? adminPublishingErrorMessage(publications.error) : null}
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
