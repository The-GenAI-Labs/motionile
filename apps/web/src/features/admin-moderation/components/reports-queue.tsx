"use client";

import { FlagIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { FilterPanel, optionsFromValues, SelectFilter } from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import { adminModerationErrorMessage } from "@/features/admin-moderation/errors";
import { useReports } from "@/features/admin-moderation/hooks/use-admin-moderation";
import { adminModerationPaths } from "@/features/admin-moderation/paths";
import {
  filtersFrom,
  MODERATION_REASONS,
  moderationReasonLabels,
  REPORT_STATUSES,
  reportStatusLabels,
  subjectTypeLabels,
} from "@/features/admin-moderation/schemas/admin-moderation.schema";
import type { ReportSummary } from "@/features/admin-moderation/types/admin-moderation.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDateTime } from "@/lib/utils/format";

const column = createDataTableColumnHelper<ReportSummary>();

const columns = [
  column.display({
    id: "reason",
    header: "Reason",
    cell: ({ row }) => (
      <Link
        href={adminModerationPaths.report(row.original.id)}
        className="rounded-sm font-medium underline-offset-4 hover:underline focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
      >
        {moderationReasonLabels[row.original.reason]}
      </Link>
    ),
  }),
  column.display({
    id: "subject",
    header: "Subject",
    cell: ({ row }) => subjectTypeLabels[row.original.subjectType] ?? row.original.subjectType,
  }),
  column.display({
    id: "source",
    header: "Source",
    cell: ({ row }) => (row.original.source === "system" ? "Automatic" : "User report"),
  }),
  column.display({
    id: "status",
    header: "Status",
    cell: ({ row }) => (
      <Badge variant={row.original.status === "open" ? "destructive" : "outline"}>
        {reportStatusLabels[row.original.status]}
      </Badge>
    ),
  }),
  column.display({
    id: "created",
    header: "Reported",
    cell: ({ row }) => formatDateTime(row.original.createdAt),
  }),
];

export function ReportsQueue() {
  const [status, setStatus] = useState("open");
  const [reason, setReason] = useState("");
  const filters = filtersFrom(status, reason);
  const reports = useReports(filters);
  const rows = flattenCursorPages(reports.data?.pages);
  return (
    <div className="space-y-5">
      <FilterPanel
        label="Report filters"
        onClear={() => {
          setStatus("");
          setReason("");
        }}
      >
        <SelectFilter
          id="report-status"
          label="Status"
          value={status}
          options={optionsFromValues(REPORT_STATUSES, reportStatusLabels)}
          onChange={setStatus}
        />
        <SelectFilter
          id="report-reason"
          label="Reason"
          value={reason}
          options={optionsFromValues(MODERATION_REASONS, moderationReasonLabels)}
          onChange={setReason}
        />
      </FilterPanel>
      <PagedTable
        caption="Content reports"
        columns={columns}
        rows={rows}
        getRowId={(report) => report.id}
        isPending={reports.isPending}
        errorMessage={reports.isError ? adminModerationErrorMessage(reports.error) : null}
        onRetry={() => {
          void reports.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={FlagIcon}
            title="No reports here"
            description={
              status === "open"
                ? "Every report has been handled. New reports from share pages, the voices page and the job-velocity check appear here."
                : "No report matches these filters. Clear the filters to see every report."
            }
          />
        }
        hasNextPage={reports.hasNextPage}
        isFetchingNextPage={reports.isFetchingNextPage}
        fetchNextPage={reports.fetchNextPage}
      />
    </div>
  );
}
