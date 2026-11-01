"use client";

import { useState } from "react";

import { CursorPagination } from "@/components/shared/cursor-pagination";
import { EmptyState } from "@/components/shared/empty-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { OverrideDialog } from "@/features/admin-skill-reviews/components/override-dialog";
import { adminSkillReviewErrorMessage } from "@/features/admin-skill-reviews/errors";
import { useFlaggedVersions } from "@/features/admin-skill-reviews/hooks/use-flagged-versions";
import type {
  FlaggedVersion,
  ReleasedVersion,
} from "@/features/admin-skill-reviews/types/admin-skill-reviews.types";
import {
  layerLabels,
  reasonSourceLabel,
  reasonText,
} from "@/features/skills/schemas/skills.schema";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDateTime } from "@/lib/utils/format";

interface FlaggedItemProps {
  item: FlaggedVersion;
  onReleased: (released: ReleasedVersion) => void;
}

function FlaggedItem({ item, onReleased }: FlaggedItemProps) {
  const heading = `${item.slug} version ${String(item.version)}`;
  return (
    <li>
      <article aria-label={heading} className="space-y-4 rounded-lg border bg-card p-4">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <h2 className="font-mono text-base">{heading}</h2>
            <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              <Badge variant="outline">{layerLabels[item.layer]}</Badge>
              <span>{`Owner ${item.ownerUserId}`}</span>
              <span>{`Saved ${formatDateTime(item.createdAt)}`}</span>
            </div>
          </div>
          <OverrideDialog item={item} onReleased={onReleased} />
        </header>
        <section aria-label={`Reasons for ${heading}`} className="space-y-2">
          <h3 className="text-sm font-medium">Why it was flagged</h3>
          <ul className="space-y-1.5 text-sm">
            {item.reasons.map((reason, index) => (
              <li
                key={`${reason.code}-${reason.path ?? ""}-${String(index)}`}
                className="flex flex-col gap-0.5 rounded-md border bg-surface px-3 py-2"
              >
                <span className="text-subtle-foreground">{reasonText(reason)}</span>
                <span className="font-mono text-xs text-muted-foreground">
                  {reasonSourceLabel(reason.source)} · {reason.code}
                  {reason.path ? ` · ${reason.path}` : ""}
                </span>
              </li>
            ))}
          </ul>
        </section>
        <details className="text-sm">
          <summary className="cursor-pointer rounded-sm font-medium focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none">
            {`Skill text of ${heading}`}
          </summary>
          <pre className="mt-2 max-h-96 overflow-auto rounded-md border bg-surface p-3 font-mono text-xs whitespace-pre-wrap">
            {item.body}
          </pre>
        </details>
      </article>
    </li>
  );
}

export function FlaggedQueue() {
  const flagged = useFlaggedVersions();
  const [released, setReleased] = useState<ReleasedVersion | null>(null);
  const items = flattenCursorPages(flagged.data?.pages);
  if (flagged.isPending) {
    return <Skeleton role="status" aria-label="Loading flagged skills" className="h-64" />;
  }
  if (flagged.isError && items.length === 0) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-destructive">
        <p>{adminSkillReviewErrorMessage(flagged.error)}</p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => {
            void flagged.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }
  return (
    <div className="space-y-6">
      {released === null ? null : (
        <p role="status" className="rounded-md border bg-surface px-4 py-3 text-sm">
          {released.activated
            ? `Released ${released.slug} version ${String(released.version)}. It is now the version in use.`
            : `Released ${released.slug} version ${String(released.version)}. A newer version is already in use, so this one stays in the history.`}
        </p>
      )}
      {items.length === 0 ? (
        <EmptyState
          title="No flagged skills"
          description="Every user skill version has passed the safety scan or is still being scanned."
        />
      ) : (
        <>
          <ul className="space-y-4">
            {items.map((item) => (
              <FlaggedItem key={item.versionId} item={item} onReleased={setReleased} />
            ))}
          </ul>
          <CursorPagination
            hasNextPage={flagged.hasNextPage}
            isFetchingNextPage={flagged.isFetchingNextPage}
            fetchNextPage={flagged.fetchNextPage}
          />
        </>
      )}
    </div>
  );
}
