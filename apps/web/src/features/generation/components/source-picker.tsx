"use client";

import Link from "next/link";
import { useId } from "react";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { MAX_SOURCES_PER_VIDEO } from "@/features/generation/schemas/generation.schema";
import { useSources } from "@/features/knowledge/hooks/use-sources";
import { isSourceActive, sourceDisplayName } from "@/features/knowledge/schemas/knowledge.schema";
import { flattenCursorPages } from "@/lib/api/pagination";

interface SourcePickerProps {
  value: readonly string[];
  onChange: (next: string[]) => void;
  error?: string | undefined;
}

export function SourcePicker({ value, onChange, error }: SourcePickerProps) {
  const sources = useSources();
  const headingId = useId();
  const all = flattenCursorPages(sources.data?.pages);
  const ready = all.filter((source) => source.status === "ready");
  const reading = all.filter(isSourceActive).length;
  const full = value.length >= MAX_SOURCES_PER_VIDEO;
  return (
    <fieldset className="space-y-3" aria-describedby={error ? `${headingId}-error` : undefined}>
      <legend className="text-sm font-medium">Your sources</legend>
      <p className="text-xs text-muted-foreground">
        Ground the video in pages and documents from your{" "}
        <Link href="/knowledge" className="underline underline-offset-4">
          knowledge library
        </Link>
        . Choose up to {MAX_SOURCES_PER_VIDEO}.
      </p>
      {sources.isPending ? (
        <Skeleton role="status" aria-label="Loading your sources" className="h-12 w-full" />
      ) : null}
      {sources.isError ? (
        <p role="alert" className="text-sm text-destructive">
          Your sources could not be loaded. The video can still be made without them.
        </p>
      ) : null}
      {sources.isSuccess && ready.length === 0 ? (
        <p className="rounded-lg border border-dashed p-3 text-sm text-subtle-foreground">
          {reading > 0
            ? "Your sources are still being read. They appear here once they are ready."
            : "You have no ready sources yet. Add a web page or a document in your knowledge library to use it here."}
        </p>
      ) : null}
      {ready.length > 0 ? (
        <ul className="max-h-56 space-y-1 overflow-y-auto rounded-lg border bg-surface p-2">
          {ready.map((source) => {
            const checked = value.includes(source.id);
            const id = `${headingId}-${source.id}`;
            return (
              <li key={source.id} className="flex items-start gap-2 p-1 text-sm">
                <input
                  id={id}
                  type="checkbox"
                  checked={checked}
                  disabled={!checked && full}
                  className="mt-1 size-4 accent-primary"
                  onChange={(event) => {
                    onChange(
                      event.target.checked
                        ? [...value, source.id]
                        : value.filter((sourceId) => sourceId !== source.id),
                    );
                  }}
                />
                <Label htmlFor={id} className="flex-col items-start gap-0 font-normal">
                  <span>{sourceDisplayName(source)}</span>
                  <span className="text-xs text-muted-foreground">
                    {source.kind === "url" ? "Web page" : "Document"}
                  </span>
                </Label>
              </li>
            );
          })}
        </ul>
      ) : null}
      {sources.hasNextPage ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={sources.isFetchingNextPage}
          onClick={() => {
            void sources.fetchNextPage();
          }}
        >
          Show more sources
        </Button>
      ) : null}
      <p role="status" className="text-xs text-muted-foreground">
        {`${String(value.length)} of ${String(MAX_SOURCES_PER_VIDEO)} selected${full ? ". The limit is reached." : ""}`}
      </p>
      {error ? (
        <p id={`${headingId}-error`} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
