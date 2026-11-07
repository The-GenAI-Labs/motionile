"use client";

import { useState } from "react";

import { createDataTableColumnHelper, DataTable } from "@/components/shared/data-table";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { adminSafetyErrorMessage } from "@/features/admin-safety/errors";
import { useSafetyStatistics } from "@/features/admin-safety/hooks/use-admin-safety";
import {
  CHECK_TYPES,
  checkLabels,
  DEFAULT_STATISTICS_DAYS,
  STATISTICS_RANGES,
} from "@/features/admin-safety/schemas/admin-safety.schema";
import type { Decision, SafetyStatistics } from "@/features/admin-safety/types/admin-safety.types";
import { formatCredits, formatDate } from "@/lib/utils/format";

export interface DecisionRow {
  key: string;
  label: string;
  allow: number;
  review: number;
  block: number;
}

const emptyRow = (key: string, label: string): DecisionRow => ({
  key,
  label,
  allow: 0,
  review: 0,
  block: 0,
});

const add = (row: DecisionRow, decision: Decision, count: number): DecisionRow => ({
  ...row,
  [decision]: row[decision] + count,
});

export const checkRows = (statistics: SafetyStatistics): DecisionRow[] =>
  CHECK_TYPES.map((check) =>
    statistics.checks
      .filter((item) => item.check === check)
      .reduce(
        (row, item) => add(row, item.decision, item.count),
        emptyRow(check, checkLabels[check]),
      ),
  );

export const categoryRows = (statistics: SafetyStatistics): DecisionRow[] => {
  const rows = new Map<string, DecisionRow>();
  for (const item of statistics.categories) {
    const row = rows.get(item.category) ?? emptyRow(item.category, item.category);
    rows.set(item.category, add(row, item.decision, item.count));
  }
  return [...rows.values()].toSorted(
    (a, b) => b.block + b.review - (a.block + a.review) || a.label.localeCompare(b.label),
  );
};

const column = createDataTableColumnHelper<DecisionRow>();

const mono = (value: number) => <span className="font-mono text-sm">{formatCredits(value)}</span>;

const columnsFor = (header: string) => [
  column.display({ id: "label", header, cell: ({ row }) => row.original.label }),
  column.display({ id: "allow", header: "Allowed", cell: ({ row }) => mono(row.original.allow) }),
  column.display({ id: "review", header: "Review", cell: ({ row }) => mono(row.original.review) }),
  column.display({ id: "block", header: "Blocked", cell: ({ row }) => mono(row.original.block) }),
];

const checkColumns = columnsFor("Check");
const categoryColumns = columnsFor("Category");

function Totals({ statistics }: { statistics: SafetyStatistics }) {
  return (
    <section aria-label="Totals" className="rounded-xl border bg-surface p-4">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Open reviews</dt>
          <dd className="font-mono text-lg">{formatCredits(statistics.openReviews)}</dd>
        </div>
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Checks that were unavailable</dt>
          <dd className="font-mono text-lg">{formatCredits(statistics.unavailable)}</dd>
        </div>
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Period</dt>
          <dd className="font-mono text-lg">
            {`${formatDate(statistics.since)} to ${formatDate(statistics.until)}`}
          </dd>
        </div>
      </dl>
    </section>
  );
}

export function SafetyStatisticsPanel() {
  const [days, setDays] = useState<number>(DEFAULT_STATISTICS_DAYS);
  const statistics = useSafetyStatistics(days);
  return (
    <div className="space-y-6">
      <section
        aria-label="Period"
        className="flex flex-wrap items-center gap-2 rounded-xl border bg-surface p-4"
      >
        {STATISTICS_RANGES.map((range) => (
          <Button
            key={range}
            type="button"
            size="sm"
            variant={range === days ? "default" : "outline"}
            aria-pressed={range === days}
            onClick={() => {
              setDays(range);
            }}
          >
            {range === 1 ? "Last day" : `Last ${String(range)} days`}
          </Button>
        ))}
      </section>
      {statistics.isPending ? (
        <Skeleton role="status" aria-label="Loading statistics" className="h-64" />
      ) : null}
      {statistics.isError ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          <p>{adminSafetyErrorMessage(statistics.error)}</p>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              void statistics.refetch();
            }}
          >
            Try again
          </Button>
        </div>
      ) : null}
      {statistics.data ? (
        <>
          <Totals statistics={statistics.data} />
          <DataTable
            caption="Decisions by check"
            columns={checkColumns}
            data={checkRows(statistics.data)}
            getRowId={(row) => row.key}
          />
          <DataTable
            caption="Decisions by category"
            columns={categoryColumns}
            data={categoryRows(statistics.data)}
            getRowId={(row) => row.key}
            emptyState="No moderation categories were scored in this period."
          />
        </>
      ) : null}
    </div>
  );
}
