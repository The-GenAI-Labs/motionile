"use client";

import { ShieldCheckIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { createDataTableColumnHelper } from "@/components/shared/data-table";
import { EmptyState } from "@/components/shared/empty-state";
import { FilterPanel, optionsFromValues, SelectFilter } from "@/components/shared/filter-fields";
import { PagedTable } from "@/components/shared/paged-table";
import { Badge } from "@/components/ui/badge";
import { adminSafetyErrorMessage } from "@/features/admin-safety/errors";
import { useSafetyReviews } from "@/features/admin-safety/hooks/use-admin-safety";
import { adminSafetyPaths } from "@/features/admin-safety/paths";
import {
  CHECK_TYPES,
  checkLabels,
  decisionLabels,
  REVIEW_STATUSES,
  reviewFiltersFrom,
  reviewStatusLabels,
  SUBJECT_TYPES,
  subjectLabel,
  subjectTypeLabels,
} from "@/features/admin-safety/schemas/admin-safety.schema";
import type { SafetyReviewSummary } from "@/features/admin-safety/types/admin-safety.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDateTime } from "@/lib/utils/format";

const column = createDataTableColumnHelper<SafetyReviewSummary>();

const columns = [
  column.display({
    id: "subject",
    header: "Subject",
    cell: ({ row }) => (
      <Link
        href={adminSafetyPaths.review(row.original.id)}
        className="rounded-sm font-medium underline-offset-4 hover:underline focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
      >
        {subjectLabel(row.original.subjectType)}
      </Link>
    ),
  }),
  column.display({
    id: "check",
    header: "Check",
    cell: ({ row }) => checkLabels[row.original.check],
  }),
  column.display({
    id: "reason",
    header: "Reason",
    cell: ({ row }) => (
      <span className="font-mono text-xs">
        {row.original.topCategory ?? row.original.reasonCode ?? "None"}
      </span>
    ),
  }),
  column.display({
    id: "decision",
    header: "Decision",
    cell: ({ row }) => decisionLabels[row.original.decision],
  }),
  column.display({
    id: "status",
    header: "Status",
    cell: ({ row }) => (
      <span className="flex flex-wrap gap-1">
        <Badge variant={row.original.status === "open" ? "destructive" : "outline"}>
          {reviewStatusLabels[row.original.status]}
        </Badge>
        {row.original.isRestricted ? <Badge variant="outline">Restricted</Badge> : null}
      </span>
    ),
  }),
  column.display({
    id: "created",
    header: "Opened",
    cell: ({ row }) => formatDateTime(row.original.createdAt),
  }),
];

export function ReviewsQueue() {
  const [status, setStatus] = useState("open");
  const [check, setCheck] = useState("");
  const [subject, setSubject] = useState("");
  const filters = reviewFiltersFrom(status, check, subject);
  const reviews = useSafetyReviews(filters);
  const rows = flattenCursorPages(reviews.data?.pages);
  return (
    <div className="space-y-5">
      <FilterPanel
        label="Review filters"
        onClear={() => {
          setStatus("");
          setCheck("");
          setSubject("");
        }}
      >
        <SelectFilter
          id="safety-review-status"
          label="Status"
          value={status}
          options={optionsFromValues(REVIEW_STATUSES, reviewStatusLabels)}
          onChange={setStatus}
        />
        <SelectFilter
          id="safety-review-check"
          label="Check"
          value={check}
          options={optionsFromValues(CHECK_TYPES, checkLabels)}
          onChange={setCheck}
        />
        <SelectFilter
          id="safety-review-subject"
          label="Subject"
          value={subject}
          options={optionsFromValues(SUBJECT_TYPES, subjectTypeLabels)}
          onChange={setSubject}
        />
      </FilterPanel>
      <PagedTable
        caption="Safety reviews"
        columns={columns}
        rows={rows}
        getRowId={(review) => review.id}
        isPending={reviews.isPending}
        errorMessage={reviews.isError ? adminSafetyErrorMessage(reviews.error) : null}
        onRetry={() => {
          void reviews.refetch();
        }}
        emptyState={
          <EmptyState
            headingLevel={3}
            icon={ShieldCheckIcon}
            title="No reviews here"
            description={
              status === "open"
                ? "Every review has been resolved. Held requests, generated outputs and other flagged content appear here."
                : "No review matches these filters. Clear the filters to see every review."
            }
          />
        }
        hasNextPage={reviews.hasNextPage}
        isFetchingNextPage={reviews.isFetchingNextPage}
        fetchNextPage={reviews.fetchNextPage}
      />
    </div>
  );
}
