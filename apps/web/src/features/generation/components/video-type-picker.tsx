"use client";

import { ClapperboardIcon } from "lucide-react";
import Image from "next/image";
import { useId } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import type { FieldsKind, VideoFormat } from "@/features/generation/types/generation.types";

const THUMBNAIL_PATH = /^\/images\/formats\/[a-z0-9]+(-[a-z0-9]+)*\.webp$/;

export const fieldsKindLabels = {
  none: null,
  product: "Needs product details",
  event: "Needs event details",
  data_table: "Needs a data table",
  quotes: "Needs quotations",
} as const satisfies Record<FieldsKind, string | null>;

export const presetsText = (seconds: readonly number[]): string => {
  const labels = seconds.toSorted((left, right) => left - right).map((value) => String(value));
  if (labels.length <= 1) {
    return `${labels.join("")} seconds`;
  }
  return `${labels.slice(0, -1).join(", ")} or ${labels.at(-1) ?? ""} seconds`;
};

export const safeThumbnail = (path: string): string | null =>
  THUMBNAIL_PATH.test(path) ? path : null;

interface VideoTypePickerProps {
  formats: readonly VideoFormat[];
  isPending: boolean;
  isError: boolean;
  value: string;
  onChange: (format: VideoFormat) => void;
  onRetry: () => void;
  error?: string | null;
}

export function VideoTypePicker({
  formats,
  isPending,
  isError,
  value,
  onChange,
  onRetry,
  error = null,
}: VideoTypePickerProps) {
  const name = useId();
  const errorId = useId();
  return (
    <fieldset className="space-y-3" aria-describedby={error === null ? undefined : errorId}>
      <legend className="text-sm font-medium">Video type</legend>
      <p className="text-xs text-muted-foreground">
        The type sets the structure, pacing and length of the video. Promotional types use only the
        facts you give them.
      </p>
      {isPending ? (
        <Skeleton role="status" aria-label="Loading video types" className="h-40 w-full" />
      ) : null}
      {isError ? (
        <div role="alert" className="space-y-2 text-sm">
          <p className="text-destructive">
            Video types could not be loaded. Your video is made as an educational explainer.
          </p>
          <Button type="button" variant="outline" size="sm" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : null}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {formats.map((format) => {
          const thumbnail = safeThumbnail(format.exampleThumbnail);
          const needs = fieldsKindLabels[format.fieldsKind];
          return (
            <label key={format.slug} className="cursor-pointer">
              <input
                type="radio"
                name={name}
                value={format.slug}
                checked={format.slug === value}
                className="peer sr-only"
                onChange={() => {
                  onChange(format);
                }}
              />
              <span className="flex h-full flex-col gap-2 rounded-lg border bg-surface p-3 transition-colors peer-checked:border-ring peer-checked:bg-elevated peer-focus-visible:ring-[3px] peer-focus-visible:ring-ring hover:bg-elevated">
                <span className="relative block aspect-video overflow-hidden rounded-md bg-elevated">
                  {thumbnail === null ? (
                    <span className="grid size-full place-items-center text-muted-foreground">
                      <ClapperboardIcon aria-hidden="true" className="size-6" />
                    </span>
                  ) : (
                    <Image
                      src={thumbnail}
                      alt=""
                      fill
                      unoptimized
                      sizes="(min-width: 1280px) 20vw, (min-width: 640px) 40vw, 100vw"
                      className="object-cover"
                    />
                  )}
                </span>
                <span className="flex flex-wrap items-center gap-2 text-sm font-medium">
                  {format.title}
                  {format.isDefault ? <Badge variant="secondary">Default</Badge> : null}
                  {format.promotional ? <Badge variant="outline">Promotional</Badge> : null}
                </span>
                <span className="line-clamp-3 text-xs text-subtle-foreground">
                  {format.description}
                </span>
                <span className="font-mono text-xs text-muted-foreground">
                  {presetsText(format.durationPresetsS)}
                </span>
                {needs === null ? null : (
                  <span className="text-xs text-muted-foreground">{needs}</span>
                )}
              </span>
            </label>
          );
        })}
      </div>
      {error === null ? null : (
        <p id={errorId} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </fieldset>
  );
}
