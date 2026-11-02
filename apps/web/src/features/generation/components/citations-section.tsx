"use client";

import { ExternalLinkIcon } from "lucide-react";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  hostOf,
  safeHref,
  uniqueCitedSources,
} from "@/features/generation/schemas/job-context.schema";
import type { CachedJob, StoryboardScene } from "@/features/generation/types/generation.types";

type SceneCitations = NonNullable<CachedJob["citations"]>[number];
type Citation = SceneCitations["citations"][number];

function SourceLink({ uri }: { uri: string | null }) {
  const href = safeHref(uri);
  if (href === null) {
    return null;
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 text-sm underline underline-offset-4"
    >
      {`Open ${hostOf(uri) ?? "source"}`}
      <ExternalLinkIcon aria-hidden="true" className="size-3" />
    </a>
  );
}

function CitationChip({ citation }: { citation: Citation }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="max-w-full truncate rounded-full border bg-surface px-3 py-1 text-xs outline-none hover:bg-elevated focus-visible:ring-[3px] focus-visible:ring-ring"
        >
          {citation.sourceTitle}
        </button>
      </PopoverTrigger>
      <PopoverContent aria-label={`Source: ${citation.sourceTitle}`}>
        <div className="space-y-2">
          <p className="font-medium">{citation.sourceTitle}</p>
          {citation.heading === null ? null : (
            <p className="text-xs text-muted-foreground">{citation.heading}</p>
          )}
          <blockquote className="border-l-2 pl-3 text-sm text-subtle-foreground">
            {citation.excerpt}
          </blockquote>
          <SourceLink uri={citation.sourceUri} />
        </div>
      </PopoverContent>
    </Popover>
  );
}

const sceneLabel = (sceneId: string, scenes: readonly StoryboardScene[]): string => {
  const index = scenes.findIndex((scene) => scene.id === sceneId);
  return index === -1 ? `Scene ${sceneId}` : `Scene ${String(index + 1)}`;
};

export function CitationsSection({
  job,
  scenes,
}: {
  job: CachedJob;
  scenes: readonly StoryboardScene[];
}) {
  const cited = (job.citations ?? []).filter((scene) => scene.citations.length > 0);
  if (cited.length === 0) {
    return null;
  }
  const sources = uniqueCitedSources(job);
  return (
    <section aria-labelledby="citations-heading" className="space-y-4">
      <h2 id="citations-heading" className="text-xl font-semibold">
        Sources by scene
      </h2>
      <ul aria-label="Citations by scene" className="space-y-3">
        {cited.map((scene) => (
          <li key={scene.sceneId} className="space-y-2">
            <h3 className="text-sm font-medium">{sceneLabel(scene.sceneId, scenes)}</h3>
            <ul className="flex flex-wrap gap-2">
              {scene.citations.map((citation) => (
                <li key={citation.chunkId} className="max-w-full">
                  <CitationChip citation={citation} />
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      <div className="space-y-2">
        <h3 className="text-sm font-medium">All sources cited</h3>
        <ul aria-label="Sources cited" className="space-y-1 text-sm">
          {sources.map((source) => {
            const href = safeHref(source.uri);
            return (
              <li key={`${source.title}|${source.uri ?? ""}`} className="flex flex-wrap gap-2">
                {href === null ? (
                  <span>{source.title}</span>
                ) : (
                  <a
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="underline underline-offset-4"
                  >
                    {source.title}
                  </a>
                )}
                <span className="text-muted-foreground">
                  {hostOf(source.uri) ?? "No web address"}
                </span>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}
