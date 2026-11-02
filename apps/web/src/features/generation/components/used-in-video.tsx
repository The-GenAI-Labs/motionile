"use client";

import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import {
  hasUsedContext,
  hostOf,
  isSourceRemoved,
  partitionUsedSources,
  safeHref,
  usedSourceLabel,
  webSearchSummary,
} from "@/features/generation/schemas/job-context.schema";
import type { CachedJob, UsedSource } from "@/features/generation/types/generation.types";

function SourceItem({ source }: { source: UsedSource }) {
  const href = safeHref(source.uri);
  const host = hostOf(source.uri);
  return (
    <li className="flex flex-wrap items-center gap-2">
      {href === null ? (
        <span>{usedSourceLabel(source)}</span>
      ) : (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className="underline underline-offset-4"
        >
          {usedSourceLabel(source)}
        </a>
      )}
      {host === null ? null : <span className="text-muted-foreground">{host}</span>}
      {isSourceRemoved(source) && source.kind !== "web" ? (
        <Badge variant="outline">No longer in your library</Badge>
      ) : null}
    </li>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium">{title}</h3>
      {children}
    </div>
  );
}

export function UsedInVideo({ job }: { job: CachedJob }) {
  const summary = webSearchSummary(job);
  if (!hasUsedContext(job) && summary === null) {
    return null;
  }
  const memories = job.usedMemories ?? [];
  const skills = job.usedSkills ?? [];
  const { library, web } = partitionUsedSources(job.usedSources ?? []);
  return (
    <section aria-labelledby="used-heading" className="space-y-4 rounded-lg border bg-surface p-4">
      <h2 id="used-heading" className="text-xl font-semibold">
        Used in this video
      </h2>
      <div className="grid gap-5 sm:grid-cols-2">
        <Group title="Memories">
          {memories.length === 0 ? (
            <p className="text-sm text-muted-foreground">No memories were used.</p>
          ) : (
            <ul aria-label="Memories used" className="space-y-1 text-sm">
              {memories.map((memory) => (
                <li key={memory.id}>{memory.content}</li>
              ))}
            </ul>
          )}
        </Group>
        <Group title="Your sources">
          {library.length === 0 ? (
            <p className="text-sm text-muted-foreground">No sources from your library.</p>
          ) : (
            <ul aria-label="Library sources used" className="space-y-1 text-sm">
              {library.map((source, index) => (
                <SourceItem key={`${source.sourceId ?? "gone"}-${String(index)}`} source={source} />
              ))}
            </ul>
          )}
        </Group>
        <Group title="Web pages">
          {summary === null ? null : <p className="text-sm text-muted-foreground">{summary}</p>}
          {web.length === 0 ? null : (
            <ul aria-label="Web pages used" className="space-y-1 text-sm">
              {web.map((source, index) => (
                <SourceItem key={`${source.uri ?? "page"}-${String(index)}`} source={source} />
              ))}
            </ul>
          )}
        </Group>
        <Group title="Skills">
          {skills.length === 0 ? (
            <p className="text-sm text-muted-foreground">No skills were used.</p>
          ) : (
            <ul aria-label="Skills used" className="space-y-1 text-sm">
              {skills.map((skill) => (
                <li key={`${skill.slug}-${String(skill.version)}`} className="flex flex-wrap gap-2">
                  <span>{skill.isUser ? skill.slug : skill.name}</span>
                  <span className="font-mono text-muted-foreground">
                    {`version ${String(skill.version)}`}
                  </span>
                  {skill.isUser ? <Badge variant="secondary">Your skill</Badge> : null}
                  {skill.selection === "pinned" ? <Badge variant="outline">Pinned</Badge> : null}
                </li>
              ))}
            </ul>
          )}
        </Group>
      </div>
    </section>
  );
}
