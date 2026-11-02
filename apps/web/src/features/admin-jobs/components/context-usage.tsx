"use client";

import { createDataTableColumnHelper, DataTable } from "@/components/shared/data-table";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { DateRangeControl } from "@/features/admin-billing/components/date-range-control";
import { DetailSection } from "@/features/admin-billing/components/detail-section";
import { adminJobsErrorMessage } from "@/features/admin-jobs/errors";
import { useContextAnalytics } from "@/features/admin-jobs/hooks/use-admin-jobs";
import { useAnalyticsRange } from "@/features/admin-jobs/hooks/use-analytics-range";
import { formatMicrosUsd, formatRate } from "@/features/admin-jobs/schemas/admin-jobs.schema";
import type { ContextUsage } from "@/features/admin-jobs/types/admin-jobs.types";
import { formatCredits } from "@/lib/utils/format";

interface UsageRow {
  feature: string;
  jobs: number;
  rate: number | null;
  items: string;
}

const column = createDataTableColumnHelper<UsageRow>();

const columns = [
  column.display({ id: "feature", header: "Feature", cell: ({ row }) => row.original.feature }),
  column.display({
    id: "jobs",
    header: "Jobs using it",
    cell: ({ row }) => <span className="font-mono">{formatCredits(row.original.jobs)}</span>,
  }),
  column.display({
    id: "rate",
    header: "Share of completed jobs",
    cell: ({ row }) => <span className="font-mono">{formatRate(row.original.rate)}</span>,
  }),
  column.display({
    id: "items",
    header: "Volume",
    cell: ({ row }) => <span className="font-mono">{row.original.items}</span>,
  }),
];

export const usageRows = (data: ContextUsage): UsageRow[] => [
  {
    feature: "Memory",
    jobs: data.jobsWithMemories,
    rate: data.memoryRate,
    items: `${formatCredits(data.memoriesUsed)} memories used`,
  },
  {
    feature: "Knowledge sources",
    jobs: data.jobsWithLibrarySources,
    rate: data.librarySourceRate,
    items: `${formatCredits(data.librarySourcesUsed)} sources used`,
  },
  {
    feature: "Web search",
    jobs: data.jobsWithWebSearch,
    rate: data.webSearchRate,
    items: `${formatCredits(data.webPagesUsed)} pages used`,
  },
  {
    feature: "Your skills",
    jobs: data.jobsWithUserSkills,
    rate: data.userSkillRate,
    items: `${formatCredits(data.pinnedSkillUses)} pinned uses`,
  },
];

export function ContextUsageView({ data }: { data: ContextUsage }) {
  const summary = [
    { label: "Completed jobs", value: formatCredits(data.completedJobs) },
    { label: "Search provider calls", value: formatCredits(data.webSearchCalls) },
    { label: "Search provider cost", value: formatMicrosUsd(data.webSearchCostMicrosUsd) },
    { label: "Skill preview jobs", value: formatCredits(data.previewJobs) },
  ];
  return (
    <div className="space-y-5">
      <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {summary.map((item) => (
          <div key={item.label}>
            <dt className="text-sm text-muted-foreground">{item.label}</dt>
            <dd className="font-mono text-lg font-semibold">{item.value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-sm text-muted-foreground">
        {data.dateFrom} to {data.dateTo}.
      </p>
      <DataTable
        caption="Usage by feature"
        columns={columns}
        data={usageRows(data)}
        getRowId={(row) => row.feature}
      />
    </div>
  );
}

export function ContextUsagePanel() {
  const { from, to, range, setRange } = useAnalyticsRange();
  const usage = useContextAnalytics(range);
  return (
    <div className="space-y-4">
      <DateRangeControl from={from} to={to} onChange={setRange} />
      <DetailSection title="Memory, knowledge and web search usage">
        {usage.isPending ? (
          <Skeleton
            role="status"
            aria-hidden={false}
            aria-label="Loading usage statistics"
            className="h-64"
          />
        ) : usage.isError ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
            <p>{adminJobsErrorMessage(usage.error)}</p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                void usage.refetch();
              }}
            >
              Try again
            </Button>
          </div>
        ) : (
          <ContextUsageView data={usage.data} />
        )}
      </DetailSection>
    </div>
  );
}
