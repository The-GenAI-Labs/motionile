"use client";

import { RefreshCwIcon } from "lucide-react";
import Link from "next/link";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { DetailList, DetailSection } from "@/features/admin-billing/components/detail-section";
import { adminPublishingErrorMessage } from "@/features/admin-publishing/errors";
import {
  useMonitoredPublication,
  useReprocessTarget,
} from "@/features/admin-publishing/hooks/use-admin-publishing";
import { adminPublishingPaths } from "@/features/admin-publishing/paths";
import { canReprocess } from "@/features/admin-publishing/schemas/admin-publishing.schema";
import type {
  MonitoredPublicationDetail,
  MonitoredTarget,
} from "@/features/admin-publishing/types/admin-publishing.types";
import { PublicationStatusBadge } from "@/features/publishing/components/publications/publication-status-badge";
import { TargetStatusChip } from "@/features/publishing/components/publications/target-status-chip";
import { platformName } from "@/features/publishing/platforms";
import {
  errorClassLabels,
  formatInZone,
  warningMessage,
} from "@/features/publishing/schemas/publication.schema";
import { formatCredits, formatDateTime } from "@/lib/utils/format";

const orDash = (value: string | null | undefined): string => value ?? "-";

const when = (value: string | null | undefined): string => (value ? formatDateTime(value) : "-");

function ReprocessAction({
  publicationId,
  target,
}: {
  publicationId: string;
  target: MonitoredTarget;
}) {
  const reprocess = useReprocessTarget(publicationId);
  const name = platformName(target.platform);
  const recheck = target.status === "unknown";
  return (
    <ConfirmDialog
      title={recheck ? `Re-check the ${name} outcome?` : `Run the ${name} post again?`}
      description={
        recheck
          ? "Motionile looks for the post on the platform again, as if the first check had not happened. It never creates a second post."
          : "The stuck post is queued again from its last checkpoint. The action is recorded in the audit log."
      }
      confirmLabel={recheck ? "Re-check" : "Run again"}
      error={reprocess.isError ? adminPublishingErrorMessage(reprocess.error) : null}
      onConfirm={async () => {
        await reprocess.mutateAsync(target.id);
      }}
      trigger={
        <Button type="button" variant="outline" size="sm" aria-label={`Reprocess ${name}`}>
          <RefreshCwIcon aria-hidden="true" /> Reprocess
        </Button>
      }
    />
  );
}

function TargetPanel({
  publication,
  target,
}: {
  publication: MonitoredPublicationDetail;
  target: MonitoredTarget;
}) {
  const name = platformName(target.platform);
  return (
    <li>
      <article aria-label={name} className="space-y-4 rounded-lg border bg-card p-4">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <h3 className="font-semibold">{name}</h3>
            <TargetStatusChip status={target.status} />
            <span className="font-mono text-xs text-muted-foreground">{target.id}</span>
          </div>
          {canReprocess(target, publication.status) ? (
            <ReprocessAction publicationId={publication.id} target={target} />
          ) : null}
        </header>
        <DetailList
          items={[
            { label: "Aspect", value: target.aspect },
            { label: "Stage", value: orDash(target.stage) },
            { label: "Attempts", value: formatCredits(target.attempts) },
            { label: "Last attempt", value: when(target.lastAttemptAt) },
            { label: "Next attempt", value: when(target.nextAttemptAt) },
            { label: "Status checks", value: formatCredits(target.reconcileAttempts) },
            { label: "Unknown since", value: when(target.unknownSince) },
            { label: "Resolution", value: orDash(target.resolution) },
            { label: "Published", value: when(target.publishedAt) },
            {
              label: "Credits (reserved / charged)",
              value: `${formatCredits(target.creditsReserved)} / ${formatCredits(target.creditsCharged)}`,
            },
            { label: "Platform post ID", value: orDash(target.externalPostId) },
            {
              label: "Waits for",
              value:
                target.dependsOn.length === 0
                  ? "-"
                  : target.dependsOn.map((id) => id.slice(0, 8)).join(", "),
            },
          ]}
        />
        {target.errorClass || target.lastError || target.lastErrorCode ? (
          <section
            aria-label={`Error of the ${name} post`}
            className="space-y-1 rounded-md border border-destructive/60 bg-destructive/10 p-3 text-sm"
          >
            {target.errorClass ? (
              <p className="font-medium">{`Class: ${errorClassLabels[target.errorClass]} (${target.errorClass})`}</p>
            ) : null}
            {target.lastErrorCode ? (
              <p className="font-mono text-xs">{target.lastErrorCode}</p>
            ) : null}
            {target.lastError ? <p className="text-subtle-foreground">{target.lastError}</p> : null}
          </section>
        ) : null}
        {target.warnings.length > 0 ? (
          <ul aria-label={`Warnings of the ${name} post`} className="space-y-1 text-sm">
            {target.warnings.map((code) => (
              <li key={code}>
                <span className="font-mono text-xs">{code}</span>
                <span className="text-subtle-foreground">{` ${warningMessage(code)}`}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {target.externalUrl ? (
          <p className="break-all font-mono text-xs text-muted-foreground">{target.externalUrl}</p>
        ) : null}
      </article>
    </li>
  );
}

function Loaded({ publication }: { publication: MonitoredPublicationDetail }) {
  const { summary } = publication;
  return (
    <div className="space-y-6">
      <DetailSection
        title="Publication"
        actions={<PublicationStatusBadge status={publication.status} />}
      >
        <DetailList
          items={[
            { label: "ID", value: <span className="font-mono">{publication.id}</span> },
            {
              label: "User",
              value: (
                <Link
                  href={{ pathname: adminPublishingPaths.user(publication.userId) }}
                  className="rounded-sm font-mono hover:underline focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
                >
                  {publication.userId}
                </Link>
              ),
            },
            {
              label: "Job",
              value: (
                <Link
                  href={{ pathname: `/admin/jobs/${publication.jobId}` }}
                  className="rounded-sm font-mono hover:underline focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
                >
                  {publication.jobId}
                </Link>
              ),
            },
            { label: "Created", value: formatDateTime(publication.createdAt) },
            { label: "Started", value: when(publication.startedAt) },
            { label: "Completed", value: when(publication.completedAt) },
            { label: "Cancelled", value: when(publication.cancelledAt) },
            {
              label: "Scheduled for",
              value: publication.scheduledAt
                ? formatInZone(publication.scheduledAt, publication.timezone)
                : "-",
            },
            {
              label: "Published / failed / unknown",
              value: `${String(summary.published)} / ${String(summary.failed)} / ${String(summary.unknown)} of ${String(summary.total)}`,
            },
            {
              label: "Credits (reserved / charged)",
              value: `${formatCredits(summary.creditsReserved)} / ${formatCredits(summary.creditsCharged)}`,
            },
          ]}
        />
      </DetailSection>
      <section aria-labelledby="monitor-targets-heading" className="space-y-3">
        <h2 id="monitor-targets-heading" className="text-xl font-semibold">
          Targets
        </h2>
        <ul className="grid gap-4">
          {publication.targets.map((target) => (
            <TargetPanel key={target.id} publication={publication} target={target} />
          ))}
        </ul>
      </section>
    </div>
  );
}

export function MonitorDetail({ publicationId }: { publicationId: string }) {
  const publication = useMonitoredPublication(publicationId);
  if (publication.isPending) {
    return <Skeleton role="status" aria-label="Loading publication" className="h-96 w-full" />;
  }
  if (publication.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminPublishingErrorMessage(publication.error)}</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void publication.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  return <Loaded publication={publication.data} />;
}
