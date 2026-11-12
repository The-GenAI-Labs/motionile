"use client";

import { LockIcon } from "lucide-react";
import Link from "next/link";

import { createDataTableColumnHelper, DataTable } from "@/components/shared/data-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { DetailList, DetailSection } from "@/features/admin-billing/components/detail-section";
import { ResolveReviewDialog } from "@/features/admin-safety/components/resolve-review-dialog";
import { adminSafetyErrorMessage } from "@/features/admin-safety/errors";
import { useSafetyReview } from "@/features/admin-safety/hooks/use-admin-safety";
import { adminSafetyPaths } from "@/features/admin-safety/paths";
import {
  checkLabels,
  decisionLabels,
  formatScore,
  reviewStatusLabels,
  subjectLabel,
} from "@/features/admin-safety/schemas/admin-safety.schema";
import type {
  SafetyHistoryItem,
  SafetyReviewDetail,
} from "@/features/admin-safety/types/admin-safety.types";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { formatDateTime } from "@/lib/utils/format";

const linkClass =
  "rounded-sm font-mono underline underline-offset-4 hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none";

const historyColumn = createDataTableColumnHelper<SafetyHistoryItem>();

const historyColumns = [
  historyColumn.display({
    id: "when",
    header: "When",
    cell: ({ row }) => formatDateTime(row.original.createdAt),
  }),
  historyColumn.display({
    id: "subject",
    header: "Subject",
    cell: ({ row }) => subjectLabel(row.original.subjectType),
  }),
  historyColumn.display({
    id: "check",
    header: "Check",
    cell: ({ row }) => checkLabels[row.original.check],
  }),
  historyColumn.display({
    id: "decision",
    header: "Decision",
    cell: ({ row }) => decisionLabels[row.original.decision],
  }),
  historyColumn.display({
    id: "reason",
    header: "Reason",
    cell: ({ row }) => (
      <span className="font-mono text-xs">{row.original.reasonCode ?? "None"}</span>
    ),
  }),
];

function ReviewActions({ review }: { review: SafetyReviewDetail }) {
  const { can } = usePermissions();
  if (review.status !== "open") {
    return (
      <p className="text-sm text-muted-foreground">
        {`This review was ${reviewStatusLabels[review.status].toLowerCase()}${review.resolvedAt === null ? "" : ` on ${formatDateTime(review.resolvedAt)}`}.`}
      </p>
    );
  }
  if (review.isRestricted && !can("safety.settings")) {
    return (
      <p className="text-sm text-muted-foreground">
        Only holders of the safety settings permission can resolve restricted reviews.
      </p>
    );
  }
  return (
    <div className="flex flex-wrap gap-2">
      <ResolveReviewDialog reviewId={review.id} outcome="approve" />
      <ResolveReviewDialog reviewId={review.id} outcome="reject" />
    </div>
  );
}

function RestrictedNotice({ review }: { review: SafetyReviewDetail }) {
  return (
    <div role="note" className="flex items-start gap-3 rounded-md border bg-background p-3 text-sm">
      <LockIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <div className="space-y-1">
        <p className="font-medium">Restricted review</p>
        <p className="text-subtle-foreground">
          The content, its scores and the provider request are never shown for restricted reviews.
          Follow the child-safety runbook; resolving the review never shortens the legal hold.
        </p>
        {review.legalHoldUntil === null ? null : (
          <p className="text-subtle-foreground">{`Evidence is preserved until ${formatDateTime(review.legalHoldUntil)}.`}</p>
        )}
      </div>
    </div>
  );
}

function ScoresTable({ scores }: { scores: Record<string, number> }) {
  const entries = Object.entries(scores).toSorted((a, b) => b[1] - a[1]);
  if (entries.length === 0) {
    return <p className="text-sm text-muted-foreground">No category scores were recorded.</p>;
  }
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">Category scores</caption>
      <thead>
        <tr className="text-left text-muted-foreground">
          <th scope="col" className="py-1 font-normal">
            Category
          </th>
          <th scope="col" className="py-1 text-right font-normal">
            Score
          </th>
        </tr>
      </thead>
      <tbody>
        {entries.map(([category, score]) => (
          <tr key={category} className="border-t">
            <th scope="row" className="py-1 text-left font-mono font-normal">
              {category}
            </th>
            <td className="py-1 text-right font-mono">{formatScore(score)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ContentSection({ review }: { review: SafetyReviewDetail }) {
  if (review.isRestricted) {
    return <RestrictedNotice review={review} />;
  }
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="space-y-1">
        <h3 className="text-sm font-medium">Excerpt</h3>
        {review.excerpt === null ? (
          <p className="text-sm text-muted-foreground">No excerpt was stored for this content.</p>
        ) : (
          <blockquote className="rounded-md border bg-background p-3 font-mono text-sm break-words whitespace-pre-wrap">
            {review.excerpt}
          </blockquote>
        )}
        <p className="text-xs text-muted-foreground">
          Untrusted text, shown as plain text and cut to 200 characters.
        </p>
      </div>
      <div className="space-y-1">
        <h3 className="text-sm font-medium">Scores</h3>
        <ScoresTable scores={review.categoryScores} />
      </div>
    </div>
  );
}

export function ReviewDetailView({ reviewId }: { reviewId: string }) {
  const review = useSafetyReview(reviewId);
  if (review.isPending) {
    return <Skeleton role="status" aria-label="Loading the review" className="h-72" />;
  }
  if (review.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminSafetyErrorMessage(review.error)}</p>
        <Button asChild variant="outline" size="sm">
          <Link href={adminSafetyPaths.root}>Back to the queue</Link>
        </Button>
      </div>
    );
  }
  const data = review.data;
  return (
    <div className="space-y-6">
      <DetailSection title="Review" actions={<ReviewActions review={data} />}>
        <div className="flex flex-wrap gap-2">
          <Badge variant={data.status === "open" ? "destructive" : "outline"}>
            {reviewStatusLabels[data.status]}
          </Badge>
          <Badge variant="outline">{decisionLabels[data.decision]}</Badge>
          {data.isRestricted ? <Badge variant="outline">Restricted</Badge> : null}
        </div>
        <DetailList
          items={[
            { label: "Subject", value: subjectLabel(data.subjectType) },
            { label: "Check", value: checkLabels[data.check] },
            {
              label: "Reason",
              value: <span className="font-mono">{data.reasonCode ?? "None"}</span>,
            },
            {
              label: "Top category",
              value: <span className="font-mono">{data.topCategory ?? "None"}</span>,
            },
            {
              label: "Provider",
              value: (
                <span className="font-mono">
                  {data.model === null ? data.provider : `${data.provider} (${data.model})`}
                </span>
              ),
            },
            { label: "Opened", value: formatDateTime(data.createdAt) },
            {
              label: "Video",
              value:
                data.jobId === null ? (
                  "None"
                ) : (
                  <Link href={adminSafetyPaths.job(data.jobId)} className={linkClass}>
                    {data.jobId}
                  </Link>
                ),
            },
            {
              label: "Subject ID",
              value: <span className="font-mono">{data.subjectId ?? "None"}</span>,
            },
            {
              label: "Request ID",
              value: <span className="font-mono">{data.requestId ?? "None"}</span>,
            },
          ]}
        />
        <ContentSection review={data} />
        {data.notes === null ? null : (
          <div className="space-y-1">
            <h3 className="text-sm font-medium">Reviewer notes</h3>
            <p className="text-sm whitespace-pre-wrap">{data.notes}</p>
          </div>
        )}
      </DetailSection>
      {data.user === null ? null : (
        <DetailSection title="Account history">
          <DetailList
            items={[
              {
                label: "Account",
                value: (
                  <Link href={adminSafetyPaths.user(data.user.id)} className={linkClass}>
                    {data.user.id}
                  </Link>
                ),
              },
              {
                label: "Flagged in the last 90 days",
                value: <span className="font-mono">{String(data.user.flaggedLast90Days)}</span>,
              },
            ]}
          />
          <DataTable
            caption="Recent safety decisions for this account"
            columns={historyColumns}
            data={data.user.history}
            getRowId={(item) => item.id}
            emptyState="No earlier safety decisions."
          />
        </DetailSection>
      )}
    </div>
  );
}
