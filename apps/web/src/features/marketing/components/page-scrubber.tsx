import { BrandMarkIcon } from "@/components/shared/brand-mark-icon";

const chapters = [
  { title: "Intro", href: "#intro", timeline: "[--chapter-timeline:--mo-chapter-1]" },
  { title: "Edit by asking", href: "#edits", timeline: "[--chapter-timeline:--mo-chapter-2]" },
  { title: "Features", href: "#features", timeline: "[--chapter-timeline:--mo-chapter-3]" },
  { title: "How it works", href: "#how-it-works", timeline: "[--chapter-timeline:--mo-chapter-4]" },
  { title: "Gallery", href: "#gallery", timeline: "[--chapter-timeline:--mo-chapter-5]" },
  { title: "Who it is for", href: "#audiences", timeline: "[--chapter-timeline:--mo-chapter-6]" },
  { title: "Topics", href: "#topics", timeline: "[--chapter-timeline:--mo-chapter-7]" },
  { title: "Start", href: "#start", timeline: "[--chapter-timeline:--mo-chapter-8]" },
] as const;

export function PageScrubber() {
  return (
    <nav
      aria-label="Chapters"
      className="page-scrubber fixed bottom-4 left-1/2 z-30 hidden w-[min(100%-2rem,44rem)] -translate-x-1/2 items-center gap-4 rounded-full border border-foreground/15 bg-ink/75 py-2 pr-5 pl-4 shadow-2xl shadow-ink/60 backdrop-blur-2xl backdrop-saturate-150 scrubbing:flex"
    >
      <BrandMarkIcon className="size-4" />
      <span aria-hidden="true" className="page-timecode w-9 font-mono text-xs tabular-nums" />
      <ol className="flex flex-1 items-center gap-1">
        {chapters.map((chapter) => (
          <li key={chapter.href} className="flex-1">
            <a
              href={chapter.href}
              className="group relative flex h-7 items-center rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
            >
              <span className="h-1 w-full overflow-hidden rounded-full bg-foreground/20 transition-[height] duration-200 group-hover:h-2 group-focus-visible:h-2">
                <span
                  className={`chapter-fill block h-full rounded-full bg-hot ${chapter.timeline}`}
                />
              </span>
              <span className="pointer-events-none absolute bottom-full left-1/2 mb-3 -translate-x-1/2 rounded-md border border-foreground/15 bg-ink px-2.5 py-1 text-xs whitespace-nowrap opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100">
                {chapter.title}
              </span>
            </a>
          </li>
        ))}
      </ol>
      <span aria-hidden="true" className="font-mono text-xs text-muted-foreground tabular-nums">
        0:46
      </span>
    </nav>
  );
}
