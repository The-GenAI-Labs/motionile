import { SparklesIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { CachedJob } from "@/features/generation/types/generation.types";
import {
  disclosureLabels,
  disclosureSummaries,
  effectiveDisclosure,
  MADE_WITH_AI,
} from "@/features/library/ai-disclosure";
import { countLabel } from "@/features/library/media-credits";

export const disclosureFacts = (job: CachedJob): string[] => {
  const summary = job.mediaSummary;
  return [
    "Script and storyboard written with AI",
    job.options.voiceIsCloned
      ? "Narration in your cloned voice"
      : "Narration in a synthetic built-in voice",
    summary === null || summary === undefined || summary.generated === 0
      ? null
      : `${countLabel(summary.generated, "scene image or clip", "scene images or clips")} generated with AI`,
    summary === null || summary === undefined || summary.stock === 0
      ? null
      : countLabel(
          summary.stock,
          "licensed stock photo or video",
          "licensed stock photos or videos",
        ),
    summary === null || summary === undefined || summary.uploaded === 0
      ? null
      : `${countLabel(summary.uploaded, "image", "images")} you uploaded`,
  ].filter((fact) => fact !== null);
};

interface DisclosurePanelProps {
  job: CachedJob;
  credentialsNote: string | null;
}

export function DisclosurePanel({ job, credentialsNote }: DisclosurePanelProps) {
  const disclosure = effectiveDisclosure(job.aiDisclosure);
  return (
    <section
      aria-labelledby="disclosure-heading"
      className="space-y-3 rounded-lg border bg-surface p-4"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="disclosure-heading" className="flex items-center gap-2 text-sm font-semibold">
          <SparklesIcon aria-hidden="true" className="size-4" />
          {MADE_WITH_AI}
        </h3>
        {disclosure === "realistic_synthetic" ? (
          <Badge variant="outline">{disclosureLabels.realistic_synthetic}</Badge>
        ) : null}
      </div>
      <p className="text-sm text-subtle-foreground">{disclosureSummaries[disclosure]}</p>
      <ul aria-label="How AI was used" className="list-disc space-y-1 pl-5 text-sm">
        {disclosureFacts(job).map((fact) => (
          <li key={fact}>{fact}</li>
        ))}
      </ul>
      {credentialsNote === null ? null : (
        <p className="text-xs text-muted-foreground">{credentialsNote}</p>
      )}
    </section>
  );
}
