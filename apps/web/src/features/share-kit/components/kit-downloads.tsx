"use client";

import { DownloadIcon } from "lucide-react";

import {
  aspectDescriptions,
  aspectLabels,
  playableRenditions,
} from "@/features/library/schemas/library.schema";
import type { Rendition } from "@/features/library/types/library.types";

const linkClass =
  "rounded-sm underline underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring";

interface KitDownloadsProps {
  renditions: readonly Rendition[] | undefined;
  failed: boolean;
}

export function KitDownloads({ renditions, failed }: KitDownloadsProps) {
  const ready = playableRenditions(renditions ?? []);
  return (
    <section aria-labelledby="kit-downloads" className="space-y-2">
      <h3 id="kit-downloads" className="text-sm font-semibold">
        Download each version
      </h3>
      {failed ? (
        <p role="alert" className="text-sm text-destructive">
          The download links could not be loaded.
        </p>
      ) : ready.length === 0 ? (
        <p className="text-sm text-muted-foreground">No finished versions yet.</p>
      ) : (
        <ul aria-label="Versions to download" className="space-y-2">
          {ready.map((rendition) => {
            const label = `${aspectLabels[rendition.aspect]} ${aspectDescriptions[rendition.aspect].toLowerCase()}`;
            return (
              <li
                key={rendition.id}
                className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm"
              >
                <a
                  href={rendition.url}
                  download
                  rel="noopener"
                  aria-label={`Download ${label} video`}
                  className={`inline-flex items-center gap-2 font-medium ${linkClass}`}
                >
                  <DownloadIcon aria-hidden="true" className="size-4" />
                  {label}
                </a>
                {rendition.subtitlesSrtUrl ? (
                  <a
                    href={rendition.subtitlesSrtUrl}
                    download
                    rel="noopener"
                    aria-label={`Download ${label} subtitles as SRT`}
                    className={`text-subtle-foreground ${linkClass}`}
                  >
                    Subtitles (SRT)
                  </a>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
