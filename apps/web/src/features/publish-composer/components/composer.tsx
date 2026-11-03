"use client";

import { LockIcon, VideoOffIcon } from "lucide-react";
import Link from "next/link";

import { EmptyState } from "@/components/shared/empty-state";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { generationErrorMessage } from "@/features/generation/errors";
import { useJob } from "@/features/generation/hooks/use-job";
import { useFlags } from "@/features/platform/hooks/use-flags";
import { ComposerForm } from "@/features/publish-composer/components/composer-form";
import { GLOBAL_PUBLISHING_FLAG } from "@/features/publishing/platforms";
import { ApiError } from "@/lib/api/api-error";

export function Composer({ jobId }: { jobId: string }) {
  const flags = useFlags();
  const query = useJob(jobId);
  const job = query.data;

  if (flags.isPending || query.isPending) {
    return (
      <div role="status" aria-label="Loading the composer" className="space-y-4">
        <Skeleton className="h-12 w-2/3" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (flags.data?.flags[GLOBAL_PUBLISHING_FLAG] !== true) {
    return (
      <EmptyState
        icon={LockIcon}
        title="Publishing is not available yet"
        description="Publishing to your accounts is being rolled out. You can still download your video and use the share kit from the video page."
        action={
          <Button asChild variant="outline">
            <Link href={`/jobs/${jobId}`}>Back to your video</Link>
          </Button>
        }
      />
    );
  }
  if (job === undefined) {
    const notFound = ApiError.from(query.error).status === 404;
    return (
      <div role="alert" className="space-y-3">
        <p className="text-destructive">{generationErrorMessage(query.error)}</p>
        {notFound ? (
          <Button asChild variant="outline">
            <Link href="/library">Back to your library</Link>
          </Button>
        ) : (
          <Button
            type="button"
            variant="outline"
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
  if (job.status !== "completed" || job.renderId === null) {
    return (
      <EmptyState
        icon={VideoOffIcon}
        title="Only a finished video can be published"
        description="Wait for the video to finish, then come back to publish it."
        action={
          <Button asChild variant="outline">
            <Link href={`/jobs/${jobId}`}>Back to your video</Link>
          </Button>
        }
      />
    );
  }
  return <ComposerForm job={job} renderId={job.renderId} />;
}
