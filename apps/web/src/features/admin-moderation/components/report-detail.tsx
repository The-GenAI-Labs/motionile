"use client";

import Link from "next/link";
import { useState } from "react";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { DetailList, DetailSection } from "@/features/admin-billing/components/detail-section";
import { ReportActionDialog } from "@/features/admin-moderation/components/report-action-dialog";
import { adminModerationErrorMessage } from "@/features/admin-moderation/errors";
import {
  useLiftLimits,
  useReport,
  useUnblockShareLink,
} from "@/features/admin-moderation/hooks/use-admin-moderation";
import { adminModerationPaths } from "@/features/admin-moderation/paths";
import {
  moderationReasonLabels,
  reportActionLabels,
  reportStatusLabels,
  subjectTypeLabels,
} from "@/features/admin-moderation/schemas/admin-moderation.schema";
import type { ReportDetail } from "@/features/admin-moderation/types/admin-moderation.types";
import { safeHref } from "@/features/generation/schemas/job-context.schema";
import { formatDateTime } from "@/lib/utils/format";

function LiftLimitsButton({ userId }: { userId: string }) {
  const lift = useLiftLimits();
  const [error, setError] = useState<string | null>(null);
  return (
    <ConfirmDialog
      title="Lift the limits on this account?"
      description="The owner can start new videos again at once."
      confirmLabel="Lift limits"
      error={error}
      onConfirm={async () => {
        try {
          setError(null);
          await lift.mutateAsync(userId);
        } catch (failure) {
          setError(adminModerationErrorMessage(failure));
          throw failure;
        }
      }}
      trigger={
        <Button variant="outline" size="sm">
          Lift limits
        </Button>
      }
    />
  );
}

function UnblockShareButton({ shareLinkId }: { shareLinkId: string }) {
  const unblock = useUnblockShareLink();
  const [error, setError] = useState<string | null>(null);
  return (
    <ConfirmDialog
      title="Unblock this share link?"
      description="The owner can share the video again. The link itself stays revoked; the owner creates a new one."
      confirmLabel="Unblock"
      error={error}
      onConfirm={async () => {
        try {
          setError(null);
          await unblock.mutateAsync(shareLinkId);
        } catch (failure) {
          setError(adminModerationErrorMessage(failure));
          throw failure;
        }
      }}
      trigger={
        <Button variant="outline" size="sm">
          Unblock share link
        </Button>
      }
    />
  );
}

function ReportActions({ report }: { report: ReportDetail }) {
  if (report.status !== "open") {
    return (
      <p className="text-sm text-muted-foreground">
        {`This report was ${reportStatusLabels[report.status].toLowerCase()}${report.handledAt === null ? "" : ` on ${formatDateTime(report.handledAt)}`}.`}
      </p>
    );
  }
  const canDisable = report.share !== null && report.share.blockedAt === null;
  const canSuspend = report.owner !== null && report.owner.status !== "suspended";
  return (
    <div className="flex flex-wrap gap-2">
      {canDisable ? <ReportActionDialog reportId={report.id} action="disable-share-link" /> : null}
      {canSuspend ? <ReportActionDialog reportId={report.id} action="suspend-owner" /> : null}
      {report.owner === null ? null : (
        <ReportActionDialog reportId={report.id} action="apply-limits" />
      )}
      <ReportActionDialog reportId={report.id} action="dismiss" />
    </div>
  );
}

export function ReportDetailView({ reportId }: { reportId: string }) {
  const report = useReport(reportId);
  const [openedAt] = useState(() => Date.now());
  if (report.isPending) {
    return <Skeleton role="status" aria-label="Loading the report" className="h-72" />;
  }
  if (report.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminModerationErrorMessage(report.error)}</p>
        <Button asChild variant="outline" size="sm">
          <Link href={adminModerationPaths.root}>Back to the queue</Link>
        </Button>
      </div>
    );
  }
  const data = report.data;
  const shareUrl = data.share === null ? null : safeHref(data.share.url);
  const limitedUntil = data.owner?.limitedUntil ?? null;
  return (
    <div className="space-y-6">
      <DetailSection title="Report" actions={<ReportActions report={data} />}>
        <div className="flex flex-wrap gap-2">
          <Badge variant={data.status === "open" ? "destructive" : "outline"}>
            {reportStatusLabels[data.status]}
          </Badge>
          {data.action === null ? null : (
            <Badge variant="outline">{reportActionLabels[data.action] ?? data.action}</Badge>
          )}
        </div>
        <DetailList
          items={[
            { label: "Reason", value: moderationReasonLabels[data.reason] },
            { label: "Subject", value: subjectTypeLabels[data.subjectType] ?? data.subjectType },
            { label: "Source", value: data.source === "system" ? "Automatic" : "User report" },
            { label: "Reported", value: formatDateTime(data.createdAt) },
            {
              label: "Reporter",
              value: data.reporterId ?? data.reporterEmail ?? "Anonymous",
            },
            { label: "Handled by", value: data.handledBy ?? "Not yet" },
          ]}
        />
        <div className="space-y-1">
          <h3 className="text-sm font-medium">Details</h3>
          <p className="rounded-md border bg-background p-3 text-sm whitespace-pre-wrap">
            {data.details ?? "No details were given."}
          </p>
        </div>
        {data.resolution === null ? null : (
          <div className="space-y-1">
            <h3 className="text-sm font-medium">Resolution</h3>
            <p className="text-sm whitespace-pre-wrap">{data.resolution}</p>
          </div>
        )}
      </DetailSection>
      {data.share === null ? null : (
        <DetailSection
          title="Shared video"
          actions={
            data.share.blockedAt === null ? null : (
              <UnblockShareButton shareLinkId={data.share.shareLinkId} />
            )
          }
        >
          <DetailList
            items={[
              { label: "Title", value: data.share.jobTitle },
              {
                label: "Share page",
                value:
                  shareUrl === null ? (
                    <span className="font-mono">{data.share.slug}</span>
                  ) : (
                    <a
                      href={shareUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-mono underline underline-offset-4"
                    >
                      {data.share.slug}
                      <span className="sr-only"> (opens in a new tab)</span>
                    </a>
                  ),
              },
              {
                label: "Link state",
                value:
                  data.share.blockedAt !== null
                    ? `Blocked ${formatDateTime(data.share.blockedAt)}`
                    : data.share.revokedAt !== null
                      ? `Revoked ${formatDateTime(data.share.revokedAt)}`
                      : "Live",
              },
              { label: "Block reason", value: data.share.blockReason ?? "None" },
              {
                label: "Voice",
                value:
                  data.share.voiceId === null
                    ? "None"
                    : data.share.voiceIsCloned
                      ? "Cloned voice"
                      : "Built-in voice",
              },
            ]}
          />
        </DetailSection>
      )}
      {data.owner === null ? null : (
        <DetailSection
          title="Owner"
          actions={
            limitedUntil !== null && Date.parse(limitedUntil) > openedAt ? (
              <LiftLimitsButton userId={data.owner.id} />
            ) : null
          }
        >
          <DetailList
            items={[
              { label: "Name", value: data.owner.name ?? "No name" },
              { label: "Account", value: <span className="font-mono">{data.owner.id}</span> },
              { label: "Status", value: data.owner.status },
              {
                label: "New videos paused until",
                value: limitedUntil === null ? "Not paused" : formatDateTime(limitedUntil),
              },
              { label: "Earlier reports", value: String(data.owner.priorReports) },
            ]}
          />
        </DetailSection>
      )}
    </div>
  );
}
