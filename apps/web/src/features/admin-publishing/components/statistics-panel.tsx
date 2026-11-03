"use client";

import { createDataTableColumnHelper, DataTable } from "@/components/shared/data-table";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { DailyBarChart } from "@/features/admin-billing/components/daily-bar-chart";
import { adminPublishingErrorMessage } from "@/features/admin-publishing/errors";
import { usePublishingStatistics } from "@/features/admin-publishing/hooks/use-admin-publishing";
import { useStatisticsRange } from "@/features/admin-publishing/hooks/use-statistics-range";
import {
  formatAverageTime,
  formatSuccessRate,
  STATISTICS_RANGES,
} from "@/features/admin-publishing/schemas/admin-publishing.schema";
import type {
  PlatformStatistics,
  PublishingStatistics,
} from "@/features/admin-publishing/types/admin-publishing.types";
import { platformName } from "@/features/publishing/platforms";
import { formatCredits, formatDate } from "@/lib/utils/format";

const column = createDataTableColumnHelper<PlatformStatistics>();

const mono = (value: string) => <span className="font-mono text-sm">{value}</span>;

const columns = [
  column.display({
    id: "platform",
    header: "Platform",
    cell: ({ row }) => platformName(row.original.platform),
  }),
  column.display({
    id: "total",
    header: "Posts",
    cell: ({ row }) => mono(formatCredits(row.original.total)),
  }),
  column.display({
    id: "published",
    header: "Published",
    cell: ({ row }) => mono(formatCredits(row.original.published)),
  }),
  column.display({
    id: "failed",
    header: "Failed",
    cell: ({ row }) => mono(formatCredits(row.original.failed)),
  }),
  column.display({
    id: "unknown",
    header: "Unknown",
    cell: ({ row }) => mono(formatCredits(row.original.unknown)),
  }),
  column.display({
    id: "cancelled",
    header: "Cancelled",
    cell: ({ row }) => mono(formatCredits(row.original.cancelled)),
  }),
  column.display({
    id: "rate",
    header: "Success rate",
    cell: ({ row }) => mono(formatSuccessRate(row.original.successRate)),
  }),
  column.display({
    id: "time",
    header: "Average time to publish",
    cell: ({ row }) => mono(formatAverageTime(row.original.averageSecondsToPublish)),
  }),
  column.display({
    id: "credits",
    header: "Credits charged",
    cell: ({ row }) => mono(formatCredits(row.original.creditsCharged)),
  }),
];

function Totals({ statistics }: { statistics: PublishingStatistics }) {
  return (
    <section aria-label="Totals" className="rounded-xl border bg-surface p-4">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Posts in the period</dt>
          <dd className="font-mono text-lg">{formatCredits(statistics.totalTargets)}</dd>
        </div>
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Credits charged</dt>
          <dd className="font-mono text-lg">{formatCredits(statistics.totalCreditsCharged)}</dd>
        </div>
        <div className="space-y-1">
          <dt className="text-xs text-muted-foreground">Since</dt>
          <dd className="font-mono text-lg">{formatDate(statistics.since)}</dd>
        </div>
      </dl>
    </section>
  );
}

function Charts({ statistics }: { statistics: PublishingStatistics }) {
  const platforms = statistics.platforms.filter((item) => item.total > 0);
  if (platforms.length === 0) {
    return null;
  }
  return (
    <section aria-label="Posts per platform" className="space-y-3">
      <h2 className="text-xl font-semibold">Posts per platform</h2>
      <DailyBarChart
        title="Posts per platform"
        days={platforms.map((item) => platformName(item.platform))}
        series={[
          {
            key: "published",
            label: "Published",
            swatchClassName: "bg-success",
            barClassName: "fill-success",
            values: platforms.map((item) => item.published),
          },
          {
            key: "failed",
            label: "Failed or unknown",
            swatchClassName: "bg-destructive",
            barClassName: "fill-destructive",
            values: platforms.map((item) => item.failed + item.unknown),
          },
        ]}
        formatValue={formatCredits}
      />
    </section>
  );
}

export function StatisticsPanel() {
  const { days, select } = useStatisticsRange();
  const statistics = usePublishingStatistics(days);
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
              select(range);
            }}
          >
            {`Last ${String(range)} days`}
          </Button>
        ))}
      </section>
      {statistics.isPending ? (
        <Skeleton role="status" aria-label="Loading statistics" className="h-64" />
      ) : null}
      {statistics.isError ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
          <p>{adminPublishingErrorMessage(statistics.error)}</p>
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
          <Charts statistics={statistics.data} />
          <DataTable
            caption="Publishing statistics per platform"
            columns={columns}
            data={statistics.data.platforms}
            getRowId={(item) => item.platform}
            emptyState="No posts in this period."
          />
        </>
      ) : null}
    </div>
  );
}
