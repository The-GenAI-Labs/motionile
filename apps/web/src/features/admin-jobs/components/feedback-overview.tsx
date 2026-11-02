"use client";

import Link from "next/link";

import { createDataTableColumnHelper, DataTable } from "@/components/shared/data-table";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { DailyBarChart } from "@/features/admin-billing/components/daily-bar-chart";
import { DateRangeControl } from "@/features/admin-billing/components/date-range-control";
import { DetailSection } from "@/features/admin-billing/components/detail-section";
import { adminJobsErrorMessage } from "@/features/admin-jobs/errors";
import { useFeedbackAnalytics } from "@/features/admin-jobs/hooks/use-admin-jobs";
import { useAnalyticsRange } from "@/features/admin-jobs/hooks/use-analytics-range";
import { adminJobsPaths } from "@/features/admin-jobs/paths";
import { formatRate } from "@/features/admin-jobs/schemas/admin-jobs.schema";
import type { FeedbackOverview } from "@/features/admin-jobs/types/admin-jobs.types";
import { feedbackTagLabels } from "@/features/generation/schemas/generation.schema";
import { formatCredits, formatDateTime } from "@/lib/utils/format";

type RatingBucket = FeedbackOverview["distribution"][number];
type TagCount = FeedbackOverview["tags"][number];

const ratingColumn = createDataTableColumnHelper<RatingBucket>();
const tagColumn = createDataTableColumnHelper<TagCount>();

const tagLabel = (tag: string): string =>
  (feedbackTagLabels as Readonly<Record<string, string>>)[tag] ?? tag;

export const ratingShare = (bucket: RatingBucket, total: number): number | null =>
  total === 0 ? null : bucket.count / total;

export function FeedbackOverviewView({ data }: { data: FeedbackOverview }) {
  const ratingColumns = [
    ratingColumn.display({
      id: "rating",
      header: "Rating",
      cell: ({ row }) => <span className="font-mono">{`${String(row.original.rating)} of 5`}</span>,
    }),
    ratingColumn.display({
      id: "count",
      header: "Feedback",
      cell: ({ row }) => <span className="font-mono">{formatCredits(row.original.count)}</span>,
    }),
    ratingColumn.display({
      id: "share",
      header: "Share",
      cell: ({ row }) => (
        <span className="font-mono">{formatRate(ratingShare(row.original, data.total))}</span>
      ),
    }),
  ];
  const tagColumns = [
    tagColumn.display({
      id: "tag",
      header: "Tag",
      cell: ({ row }) => tagLabel(row.original.tag),
    }),
    tagColumn.display({
      id: "count",
      header: "Times used",
      cell: ({ row }) => <span className="font-mono">{formatCredits(row.original.count)}</span>,
    }),
  ];
  const summary = [
    { label: "Feedback received", value: formatCredits(data.total) },
    {
      label: "Average rating",
      value: data.averageRating === null ? "No data" : `${data.averageRating.toFixed(2)} of 5`,
    },
  ];
  return (
    <div className="space-y-5">
      <dl className="grid gap-4 sm:grid-cols-2">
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
      <DailyBarChart
        title="Feedback per day"
        days={data.days.map((day) => day.day)}
        formatValue={formatCredits}
        series={[
          {
            key: "count",
            label: "Feedback",
            swatchClassName: "bg-success",
            barClassName: "fill-success",
            values: data.days.map((day) => day.count),
          },
        ]}
      />
      <div className="grid gap-5 lg:grid-cols-2">
        <DataTable
          caption="Rating distribution"
          columns={ratingColumns}
          data={data.distribution}
          getRowId={(bucket) => String(bucket.rating)}
          maxHeight={320}
        />
        <DataTable
          caption="Tags"
          columns={tagColumns}
          data={data.tags}
          getRowId={(tag) => tag.tag}
          emptyState="No tags in this range."
          maxHeight={320}
        />
      </div>
      <section aria-labelledby="recent-comments-heading" className="space-y-3">
        <h3 id="recent-comments-heading" className="text-sm font-medium">
          Recent comments
        </h3>
        {data.recentComments.length === 0 ? (
          <p className="text-sm text-muted-foreground">No comments in this range.</p>
        ) : (
          <ul aria-label="Recent comments" className="space-y-3">
            {data.recentComments.map((item) => (
              <li key={`${item.jobId}-${item.createdAt}`} className="space-y-1 text-sm">
                <p>{item.comment}</p>
                <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <span className="font-mono">{`${String(item.rating)} of 5`}</span>
                  {item.tags.map(tagLabel).join(", ")}
                  <span>{formatDateTime(item.createdAt)}</span>
                  <Link
                    href={adminJobsPaths.job(item.jobId)}
                    className="underline underline-offset-4"
                  >
                    View job
                  </Link>
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export function FeedbackOverviewPanel() {
  const { from, to, range, setRange } = useAnalyticsRange();
  const feedback = useFeedbackAnalytics(range);
  return (
    <div className="space-y-4">
      <DateRangeControl from={from} to={to} onChange={setRange} />
      <DetailSection title="Video feedback">
        {feedback.isPending ? (
          <Skeleton
            role="status"
            aria-hidden={false}
            aria-label="Loading feedback overview"
            className="h-64"
          />
        ) : feedback.isError ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
            <p>{adminJobsErrorMessage(feedback.error)}</p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                void feedback.refetch();
              }}
            >
              Try again
            </Button>
          </div>
        ) : (
          <FeedbackOverviewView data={feedback.data} />
        )}
      </DetailSection>
    </div>
  );
}
