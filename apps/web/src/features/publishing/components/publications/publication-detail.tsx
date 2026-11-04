"use client";

import { ArrowLeftIcon, CalendarClockIcon, VideoIcon } from "lucide-react";
import Link from "next/link";

import { PageHeader } from "@/components/shared/page-header";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { CancelPublicationDialog } from "@/features/publishing/components/publications/cancel-publication-dialog";
import { PublicationStatusBadge } from "@/features/publishing/components/publications/publication-status-badge";
import { PublicationSummaryPanel } from "@/features/publishing/components/publications/publication-summary";
import { TargetCard } from "@/features/publishing/components/publications/target-card";
import { usePublicationLive } from "@/features/publishing/hooks/use-publication-live";
import {
  isMissingPublication,
  publicationErrorMessage,
} from "@/features/publishing/publication-errors";
import {
  canCancelPublication,
  formatInZone,
  PUBLICATIONS_PATH,
} from "@/features/publishing/schemas/publication.schema";
import type {
  Publication,
  PublicationConnection,
} from "@/features/publishing/types/publication.types";
import { formatDateTime } from "@/lib/utils/format";

const connectionMessages = {
  connecting: "Connecting to live updates.",
  live: "Live: this page updates as the platforms respond.",
  reconnecting: "Live updates dropped. Reconnecting.",
  polling: "Live updates are unavailable. Checking for changes every few seconds.",
} as const satisfies Record<PublicationConnection, string>;

function Schedule({ publication }: { publication: Publication }) {
  if (!publication.scheduledAt) {
    return null;
  }
  const upcoming = publication.status === "scheduled";
  return (
    <p className="flex items-center gap-2 text-sm text-subtle-foreground">
      <CalendarClockIcon aria-hidden="true" className="size-4" />
      <span>{upcoming ? "Scheduled for" : "Was scheduled for"}</span>
      <time dateTime={publication.scheduledAt} className="font-mono text-foreground">
        {formatInZone(publication.scheduledAt, publication.timezone)}
      </time>
    </p>
  );
}

function Outcome({ publication }: { publication: Publication }) {
  const { status, summary } = publication;
  if (status === "partially_failed") {
    return (
      <p className="text-sm text-subtle-foreground">
        {`${String(summary.published)} of ${String(summary.total)} posts are live. Retry the others below.`}
      </p>
    );
  }
  if (status === "failed") {
    return (
      <p className="text-sm text-subtle-foreground">
        Nothing was published. Read why below, then retry.
      </p>
    );
  }
  if (status === "cancelled") {
    return (
      <p className="text-sm text-subtle-foreground">
        This publication was cancelled and nothing was posted.
      </p>
    );
  }
  return null;
}

function Loaded({
  publication,
  connection,
}: {
  publication: Publication;
  connection: PublicationConnection | null;
}) {
  return (
    <div className="space-y-8">
      <PageHeader
        title="Publication"
        description={`Created ${formatDateTime(publication.createdAt)}.`}
        actions={
          <>
            <Button asChild variant="outline">
              <Link href={{ pathname: `/jobs/${publication.jobId}` }}>
                <VideoIcon aria-hidden="true" /> View the video
              </Link>
            </Button>
            {canCancelPublication(publication) ? (
              <CancelPublicationDialog
                publicationId={publication.id}
                scheduled={publication.status === "scheduled"}
              />
            ) : null}
          </>
        }
      />
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <PublicationStatusBadge status={publication.status} />
          <Schedule publication={publication} />
        </div>
        <Outcome publication={publication} />
        {connection === null ? null : (
          <p role="status" className="text-xs text-muted-foreground">
            {connectionMessages[connection]}
          </p>
        )}
      </div>
      <PublicationSummaryPanel publication={publication} />
      <section aria-labelledby="publication-targets-heading" className="space-y-3">
        <h2 id="publication-targets-heading" className="text-xl font-semibold">
          Posts
        </h2>
        <ul className="grid gap-4">
          {publication.targets.map((target) => (
            <TargetCard
              key={target.id}
              publicationId={publication.id}
              target={target}
              targets={publication.targets}
            />
          ))}
        </ul>
      </section>
    </div>
  );
}

export function PublicationDetail({ publicationId }: { publicationId: string }) {
  const { query, connection } = usePublicationLive(publicationId);
  if (query.isPending) {
    return <Skeleton role="status" aria-label="Loading publication" className="h-96 w-full" />;
  }
  if (query.data === undefined) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{publicationErrorMessage(query.error)}</p>
        {isMissingPublication(query.error) ? (
          <Button asChild variant="outline" size="sm">
            <Link href={{ pathname: PUBLICATIONS_PATH }}>
              <ArrowLeftIcon aria-hidden="true" /> All publications
            </Link>
          </Button>
        ) : (
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              void query.refetch();
            }}
          >
            Try again
          </Button>
        )}
      </div>
    );
  }
  return <Loaded publication={query.data} connection={connection} />;
}
