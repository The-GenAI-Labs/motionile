"use client";

import type { Route } from "next";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { CitationsSection } from "@/features/generation/components/citations-section";
import { CreditsSection } from "@/features/generation/components/credits-section";
import { DisclosurePanel } from "@/features/generation/components/disclosure-panel";
import { Downloads } from "@/features/generation/components/downloads";
import { FallbackNotices } from "@/features/generation/components/fallback-notices";
import { FeedbackWidget } from "@/features/generation/components/feedback-widget";
import { DeleteJobButton } from "@/features/generation/components/job-actions";
import { ReviseDialog } from "@/features/generation/components/revise-dialog";
import { UsedInVideo } from "@/features/generation/components/used-in-video";
import { useStoryboard } from "@/features/generation/hooks/use-storyboard";
import type { CachedJob, Job } from "@/features/generation/types/generation.types";
import { contentCredentialsNote } from "@/features/library/ai-disclosure";
import { RenderPlayer } from "@/features/library/components/render-player";
import { ShareLinkDialog } from "@/features/library/components/share-link-dialog";
import { useRenditions } from "@/features/library/hooks/use-renditions";
import type { LibraryItem } from "@/features/library/types/library.types";
import { useFlag } from "@/features/platform/hooks/use-flags";
import { ShareKitDialog } from "@/features/share-kit/components/share-kit-dialog";
import { formatCredits } from "@/lib/utils/format";

export const PUBLISHING_FLAG = "publishing.enabled";

function PublishCallToAction({ job }: { job: Job }) {
  const enabled = useFlag(PUBLISHING_FLAG);
  if (!enabled) {
    return null;
  }
  return (
    <Button asChild>
      <Link href={`/publish/${job.id}` as Route}>Publish</Link>
    </Button>
  );
}

function ShareAction({ job, renderId, title }: { job: Job; renderId: string; title: string }) {
  const renditions = useRenditions(renderId);
  const item: LibraryItem = {
    aiDisclosure: job.aiDisclosure,
    aspects: job.options.aspects,
    completedAt: job.completedAt,
    createdAt: job.createdAt,
    durationMs:
      renditions.data?.find(
        (rendition) => rendition.durationMs !== null && rendition.durationMs !== undefined,
      )?.durationMs ?? null,
    fallbackSceneIds: job.fallbackSceneIds,
    jobId: job.id,
    mediaCredits: [],
    query: job.query,
    renditions: renditions.data ?? [],
    shareSlug: null,
    thumbnailUrl: null,
    title,
  };
  return <ShareLinkDialog item={item} />;
}

function JobDisclosure({ job }: { job: CachedJob }) {
  const renditions = useRenditions(job.renderId ?? "", { enabled: job.renderId !== null });
  const note = contentCredentialsNote(
    (renditions.data ?? []).map((rendition) => rendition.contentCredentials),
  );
  return <DisclosurePanel job={job} credentialsNote={note} />;
}

export function CompletedPanel({ job }: { job: CachedJob }) {
  const storyboard = useStoryboard(job.id, true);
  const title = storyboard.data?.content.title ?? job.query;
  return (
    <div className="space-y-8">
      <section aria-labelledby="player-heading" className="space-y-3">
        <h2 id="player-heading" className="text-xl font-semibold">
          Your video
        </h2>
        {job.renderId === null ? (
          <p role="status" className="text-sm text-muted-foreground">
            The video file is being prepared.
          </p>
        ) : (
          <RenderPlayer renderId={job.renderId} title={title} />
        )}
        {job.creditsCharged === null ? null : (
          <p className="font-mono text-xs text-muted-foreground">
            {`${formatCredits(job.creditsCharged)} credits charged`}
            {job.creditsReserved > job.creditsCharged
              ? `, ${formatCredits(job.creditsReserved - job.creditsCharged)} returned`
              : ""}
          </p>
        )}
      </section>
      <JobDisclosure job={job} />
      <FallbackNotices job={job} />
      <CitationsSection job={job} scenes={storyboard.data?.content.scenes ?? []} />
      <UsedInVideo job={job} />
      <CreditsSection job={job} />
      {job.renderId === null ? null : <Downloads renderId={job.renderId} />}
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Video actions">
        {job.renderId === null ? null : (
          <ShareAction job={job} renderId={job.renderId} title={title} />
        )}
        {job.renderId === null ? null : (
          <ShareKitDialog jobId={job.id} renderId={job.renderId} title={title} />
        )}
        <ReviseDialog job={job} />
        <DeleteJobButton job={job} title={title} />
        <PublishCallToAction job={job} />
      </div>
      <FeedbackWidget job={job} />
    </div>
  );
}
