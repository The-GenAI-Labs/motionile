import { SparklesIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  disclosureLabels,
  effectiveDisclosure,
  MADE_WITH_AI,
  viewerDisclosureSummaries,
} from "@/features/library/ai-disclosure";
import { MediaCreditList } from "@/features/library/components/media-credit-list";
import { hasMediaCredits, mediaCreditsFromList } from "@/features/library/media-credits";
import type { AiDisclosure, MediaCredit } from "@/features/library/types/library.types";

interface SharedDisclosureProps {
  disclosure: AiDisclosure | null;
  mediaCredits: readonly MediaCredit[];
  musicAttribution: string | null | undefined;
}

export function SharedDisclosure({
  disclosure,
  mediaCredits,
  musicAttribution,
}: SharedDisclosureProps) {
  const kind = effectiveDisclosure(disclosure);
  const credits = mediaCreditsFromList(mediaCredits);
  return (
    <section aria-labelledby="ai-disclosure-heading" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="ai-disclosure-heading" className="flex items-center gap-2 text-base font-semibold">
          <SparklesIcon aria-hidden="true" className="size-4" />
          {MADE_WITH_AI}
        </h2>
        {kind === "realistic_synthetic" ? (
          <Badge variant="outline">{disclosureLabels.realistic_synthetic}</Badge>
        ) : null}
      </div>
      <p className="text-sm text-subtle-foreground">{viewerDisclosureSummaries[kind]}</p>
      {hasMediaCredits(credits) ? (
        <div className="space-y-2">
          <h3 className="text-xs font-medium text-muted-foreground">Media credits</h3>
          <MediaCreditList credits={credits} />
        </div>
      ) : null}
      {musicAttribution ? (
        <p className="text-sm text-muted-foreground">Music: {musicAttribution}</p>
      ) : null}
    </section>
  );
}
