import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import {
  contentCredentialsNote,
  disclosureLabels,
  effectiveDisclosure,
  MADE_WITH_AI,
  viewerDisclosureSummaries,
} from "@/features/library/ai-disclosure";
import { MediaCreditList } from "@/features/library/components/media-credit-list";
import { hasMediaCredits, mediaCreditsFromList } from "@/features/library/media-credits";
import { jobPath } from "@/features/library/schemas/library.schema";
import type { LibraryItem } from "@/features/library/types/library.types";

type VideoCreditsItem = Pick<LibraryItem, "jobId" | "aiDisclosure" | "mediaCredits" | "renditions">;

export function VideoCredits({ item }: { item: VideoCreditsItem }) {
  const headingId = `video-credits-${item.jobId}`;
  const kind = effectiveDisclosure(item.aiDisclosure);
  const credits = mediaCreditsFromList(item.mediaCredits);
  const note = contentCredentialsNote(
    item.renditions.map((rendition) => rendition.contentCredentials),
  );
  return (
    <section aria-labelledby={headingId} className="space-y-2 rounded-lg border bg-surface p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id={headingId} className="text-sm font-semibold">
          {MADE_WITH_AI}
        </h3>
        {kind === "realistic_synthetic" ? (
          <Badge variant="outline">{disclosureLabels.realistic_synthetic}</Badge>
        ) : null}
      </div>
      <p className="text-sm text-subtle-foreground">{viewerDisclosureSummaries[kind]}</p>
      {note === null ? null : <p className="text-xs text-muted-foreground">{note}</p>}
      {hasMediaCredits(credits) ? (
        <div className="space-y-2">
          <h4 className="text-xs font-medium text-muted-foreground">Media credits</h4>
          <MediaCreditList credits={credits} />
        </div>
      ) : null}
      <Link
        href={jobPath(item.jobId)}
        className="inline-block rounded-sm text-sm underline underline-offset-4 hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
      >
        See how this video was made
      </Link>
    </section>
  );
}
