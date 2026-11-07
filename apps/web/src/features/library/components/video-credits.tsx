"use client";

import Link from "next/link";
import { useId } from "react";

import { useJobMedia } from "@/features/generation/hooks/use-scene-media";
import {
  CONTENT_CREDENTIALS_NOTE,
  GENERAL_DISCLOSURE,
  MADE_WITH_AI,
} from "@/features/library/ai-disclosure";
import { MediaCreditList } from "@/features/library/components/media-credit-list";
import { hasMediaCredits, mediaCreditsFrom } from "@/features/library/media-credits";
import { jobPath } from "@/features/library/schemas/library.schema";

export function VideoCredits({ jobId }: { jobId: string }) {
  const headingId = useId();
  const media = useJobMedia(jobId);
  const credits = media.data === undefined ? null : mediaCreditsFrom(media.data);
  return (
    <section aria-labelledby={headingId} className="space-y-2 rounded-lg border bg-surface p-4">
      <h3 id={headingId} className="text-sm font-semibold">
        {MADE_WITH_AI}
      </h3>
      <p className="text-sm text-subtle-foreground">{`${GENERAL_DISCLOSURE} ${CONTENT_CREDENTIALS_NOTE}`}</p>
      {credits !== null && hasMediaCredits(credits) ? (
        <div className="space-y-2">
          <h4 className="text-xs font-medium text-muted-foreground">Media credits</h4>
          <MediaCreditList credits={credits} />
        </div>
      ) : null}
      {media.isError ? (
        <p className="text-xs text-muted-foreground">
          The media credits could not be loaded. They are listed on the video page.
        </p>
      ) : null}
      <Link
        href={jobPath(jobId)}
        className="inline-block rounded-sm text-sm underline underline-offset-4 hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
      >
        See how this video was made
      </Link>
    </section>
  );
}
