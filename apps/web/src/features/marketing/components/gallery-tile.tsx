import { ArrowUpRightIcon, PlayIcon } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";

import { createTopicHref, type GalleryVideo } from "@/config/gallery";
import { HoverVideo } from "@/features/marketing/components/hover-video";

interface GalleryTileProps {
  video: GalleryVideo;
  index: number;
  mediaClassName: string;
  showCaption?: boolean;
}

export function GalleryTile({
  video,
  index,
  mediaClassName,
  showCaption = true,
}: GalleryTileProps) {
  const number = String(index + 1).padStart(3, "0");
  const titleId = `gallery-${video.id}`;
  return (
    <article aria-labelledby={titleId} className="flex flex-col bg-ink">
      <HoverVideo
        src={video.video}
        poster={video.poster}
        className={`theme-night scroll-unclip group relative overflow-hidden rounded-2xl bg-surface text-foreground ${mediaClassName}`}
        videoClassName="size-full object-cover transition-transform duration-700 ease-out group-hover:scale-105"
      >
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-ink/85 via-ink/10 to-transparent" />
        <span
          aria-hidden="true"
          className="pointer-events-none absolute top-3 right-3 grid size-9 place-items-center rounded-full bg-ink/60 text-foreground backdrop-blur transition-colors group-hover:bg-brand group-hover:text-brand-foreground"
        >
          <PlayIcon className="size-4" />
        </span>
        <div className="absolute inset-x-0 bottom-0 flex flex-col gap-1 p-4">
          <p className="font-mono text-[0.6875rem] tracking-[0.2em] text-brand uppercase">
            {video.subject}
          </p>
          <h3 id={titleId} className="text-base font-semibold tracking-tight text-balance">
            {video.title}
          </h3>
        </div>
        <Link
          href={createTopicHref(video.topic) as Route}
          prefetch={false}
          className="absolute inset-0 rounded-xl focus-visible:ring-[3px] focus-visible:ring-brand/70 focus-visible:outline-none"
        >
          <span className="sr-only">Make a video about {video.topic}</span>
        </Link>
      </HoverVideo>
      {showCaption ? (
        <p className="flex items-center justify-between px-1 pt-2 pb-1 text-xs text-muted-foreground">
          <span className="font-mono">{number}</span>
          <span aria-hidden="true" className="inline-flex items-center gap-1">
            Make one like this
            <ArrowUpRightIcon className="size-3" />
          </span>
        </p>
      ) : null}
    </article>
  );
}
