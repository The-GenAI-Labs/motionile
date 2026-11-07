"use client";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useJobMedia } from "@/features/generation/hooks/use-scene-media";
import type { CachedJob } from "@/features/generation/types/generation.types";
import { MediaCreditList } from "@/features/library/components/media-credit-list";
import { hasMediaCredits, mediaCreditsFrom } from "@/features/library/media-credits";

export const usesSceneMedia = (job: Pick<CachedJob, "mediaSummary">): boolean =>
  (job.mediaSummary?.ready ?? 0) > 0;

export function CreditsSection({ job }: { job: CachedJob }) {
  const enabled = usesSceneMedia(job);
  const media = useJobMedia(job.id, enabled);
  if (!enabled) {
    return null;
  }
  const credits = media.data === undefined ? null : mediaCreditsFrom(media.data);
  return (
    <section
      aria-labelledby="credits-heading"
      className="space-y-3 rounded-lg border bg-surface p-4"
    >
      <h3 id="credits-heading" className="text-sm font-semibold">
        Media credits
      </h3>
      {media.isPending ? (
        <Skeleton role="status" aria-label="Loading the media credits" className="h-12 w-full" />
      ) : credits === null ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 text-sm">
          <p className="text-destructive">The media credits could not be loaded.</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void media.refetch();
            }}
          >
            Try again
          </Button>
        </div>
      ) : hasMediaCredits(credits) ? (
        <MediaCreditList credits={credits} />
      ) : (
        <p className="text-sm text-muted-foreground">
          This video uses no stock or generated media.
        </p>
      )}
    </section>
  );
}
