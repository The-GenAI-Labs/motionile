import { ExternalLinkIcon } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { safeHref } from "@/features/generation/schemas/job-context.schema";
import { ResolveTargetDialog } from "@/features/publishing/components/publications/resolve-target-dialog";
import { RetryTargetButton } from "@/features/publishing/components/publications/retry-target-button";
import { TargetStatusChip } from "@/features/publishing/components/publications/target-status-chip";
import { platformName } from "@/features/publishing/platforms";
import {
  canResolveTarget,
  canRetryTarget,
  chipStatus,
  dependenciesOf,
  errorClassGuidance,
  errorClassLabels,
  needsReconnect,
  stageLabel,
  warningMessage,
} from "@/features/publishing/schemas/publication.schema";
import { CONNECTIONS_PATH } from "@/features/publishing/schemas/publishing.schema";
import type { PublicationTarget } from "@/features/publishing/types/publication.types";
import { formatCredits, formatDateTime } from "@/lib/utils/format";

interface TargetCardProps {
  publicationId: string;
  target: PublicationTarget;
  targets: readonly PublicationTarget[];
}

const accountLabel = (target: PublicationTarget): string | null =>
  target.account?.displayName ?? target.account?.handle ?? null;

function LiveLink({ target, name }: { target: PublicationTarget; name: string }) {
  const href = safeHref(target.externalUrl);
  if (href === null) {
    return null;
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1.5 rounded-sm text-sm font-medium text-foreground underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
    >
      {`View the post on ${name}`}
      <ExternalLinkIcon aria-hidden="true" className="size-4" />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

function Progress({
  target,
  targets,
}: {
  target: PublicationTarget;
  targets: readonly PublicationTarget[];
}) {
  const waitingFor = dependenciesOf(target, targets);
  if (target.status === "pending" && waitingFor.length > 0) {
    const names = waitingFor.map((item) => platformName(item.platform)).join(" and ");
    return (
      <p className="text-sm text-subtle-foreground">
        {`Waiting for ${names} to finish first, so the video can be embedded.`}
      </p>
    );
  }
  if (target.status === "pending" && target.nextAttemptAt) {
    return (
      <p className="text-sm text-subtle-foreground">
        {`Trying again at ${formatDateTime(target.nextAttemptAt)}.`}
      </p>
    );
  }
  const stage = stageLabel(target.stage);
  if (target.status === "published" || stage === null) {
    return null;
  }
  if (
    target.status === "uploading" ||
    target.status === "publishing" ||
    target.status === "unknown"
  ) {
    return <p className="text-sm text-subtle-foreground">{stage}.</p>;
  }
  return null;
}

function Problem({ target, name }: { target: PublicationTarget; name: string }) {
  const hasProblem = target.status === "failed" || target.status === "unknown" || target.lastError;
  if (!hasProblem) {
    return null;
  }
  const errorClass = target.errorClass ?? null;
  return (
    <div
      role={target.status === "failed" || target.status === "unknown" ? "alert" : undefined}
      className="space-y-1 rounded-lg border border-destructive/60 bg-destructive/10 p-3 text-sm"
    >
      {target.status === "unknown" ? (
        <p className="font-medium">
          {`Motionile could not confirm whether the post went live on ${name}.`}
        </p>
      ) : null}
      {errorClass === null ? null : <p className="font-medium">{errorClassLabels[errorClass]}</p>}
      {errorClass === null ? null : (
        <p className="text-subtle-foreground">{errorClassGuidance[errorClass]}</p>
      )}
      {target.lastError ? (
        <p className="text-subtle-foreground">
          <span className="text-muted-foreground">{`Message from ${name}: `}</span>
          {target.lastError}
        </p>
      ) : null}
      {target.lastErrorCode ? (
        <p className="font-mono text-xs text-muted-foreground">{target.lastErrorCode}</p>
      ) : null}
    </div>
  );
}

export function TargetCard({ publicationId, target, targets }: TargetCardProps) {
  const name = platformName(target.platform);
  const account = accountLabel(target);
  const heading = account === null ? name : `${name} · ${account}`;
  const chip = chipStatus(target, targets);
  const reconnect = needsReconnect(target);
  return (
    <li>
      <article aria-label={heading} className="space-y-3 rounded-lg border bg-card p-4">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <h3 className="text-base font-semibold">{heading}</h3>
            <p className="font-mono text-xs text-muted-foreground">
              {`Aspect ${target.aspect}`}
              {target.title ? ` · ${target.title}` : ""}
            </p>
          </div>
          <TargetStatusChip status={chip} />
        </header>
        <Progress target={target} targets={targets} />
        {target.status === "published" ? (
          <div className="space-y-1">
            {target.publishedAt ? (
              <p className="text-sm text-subtle-foreground">
                {`Published ${formatDateTime(target.publishedAt)}.`}
                {target.resolution === "user_marked_published"
                  ? " You marked this post as published."
                  : ""}
              </p>
            ) : null}
            <LiveLink target={target} name={name} />
          </div>
        ) : null}
        <Problem target={target} name={name} />
        {target.warnings.length > 0 ? (
          <ul aria-label={`Notes about the ${name} post`} className="space-y-1.5 text-sm">
            {target.warnings.map((code) => (
              <li key={code} className="flex items-start gap-2 text-subtle-foreground">
                <Badge variant="outline">Note</Badge>
                <span>{warningMessage(code)}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {reconnect ? (
          <p className="text-sm">
            <Link
              href={{ pathname: CONNECTIONS_PATH }}
              className="rounded-sm underline underline-offset-4 focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
            >
              {`Reconnect ${name}`}
            </Link>
          </p>
        ) : null}
        <footer className="flex flex-wrap items-start justify-between gap-3">
          <p className="font-mono text-xs text-muted-foreground">
            {`Credits ${formatCredits(target.creditsCharged)} charged · ${formatCredits(target.creditsReserved)} reserved`}
          </p>
          <div className="flex flex-wrap gap-2">
            {canRetryTarget(target) ? (
              <RetryTargetButton
                publicationId={publicationId}
                targetId={target.id}
                platformName={name}
              />
            ) : null}
            {canResolveTarget(target) ? (
              <ResolveTargetDialog
                publicationId={publicationId}
                targetId={target.id}
                platformName={name}
              />
            ) : null}
          </div>
        </footer>
      </article>
    </li>
  );
}
