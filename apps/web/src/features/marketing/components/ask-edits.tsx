import { ArrowUpIcon } from "lucide-react";
import type { ReactNode } from "react";

import { galleryVideos } from "@/config/gallery";
import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";

function TrimDemo() {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex h-12 gap-1.5">
        <span className="clip-trim flex w-[34%] items-center overflow-hidden rounded-lg bg-clip-violet px-3 text-xs font-medium whitespace-nowrap text-brand-foreground">
          Intro
        </span>
        <span className="flex flex-1 items-center rounded-lg bg-clip-teal px-3 text-xs font-medium text-brand-foreground">
          The idea
        </span>
        <span className="flex w-[22%] items-center rounded-lg bg-clip-amber px-3 text-xs font-medium text-brand-foreground">
          Recap
        </span>
      </div>
      <p className="flex justify-between font-mono text-[0.6875rem] text-muted-foreground">
        <span>0:00</span>
        <span>0:15</span>
        <span>0:30</span>
      </p>
    </div>
  );
}

function RebrandDemo() {
  return (
    <div className="flex items-end gap-3">
      <span className="clip-rebrand h-24 flex-1 rounded-xl bg-clip-violet" />
      <span className="clip-rebrand h-16 flex-1 rounded-xl bg-clip-violet [--rebrand-delay:0.15s]" />
      <span className="clip-rebrand h-20 flex-1 rounded-xl bg-clip-violet [--rebrand-delay:0.3s]" />
      <span className="grid size-24 shrink-0 place-items-center rounded-xl border border-foreground/15 text-3xl font-semibold">
        Aa
      </span>
    </div>
  );
}

function RecutDemo() {
  return (
    <div className="relative mx-auto aspect-square h-32">
      <span
        style={{ backgroundImage: `url(${galleryVideos[7].poster})` }}
        className="recut-clip absolute inset-0 bg-cover bg-center"
      />
    </div>
  );
}

interface Edit {
  ask: string;
  result: string;
  demo: ReactNode;
}

const edits: readonly Edit[] = [
  {
    ask: "Shorten the intro to five seconds",
    result: "The storyboard is rewritten and every scene after it moves up.",
    demo: <TrimDemo />,
  },
  {
    ask: "Switch everything to my brand colours",
    result: "Your colours, fonts and logo are applied to every frame.",
    demo: <RebrandDemo />,
  },
  {
    ask: "Cut a vertical version for Shorts",
    result: "The same storyboard renders to 16:9, 9:16 and 1:1.",
    demo: <RecutDemo />,
  },
];

export function AskEdits() {
  return (
    <section
      id="edits"
      aria-labelledby="edits-title"
      className="chapter-2 theme-night bg-ink py-20 text-foreground sm:py-28"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="edits-title"
          label="Edit by asking"
          title={
            <>
              No clips to drag. <Mark>Say it</Mark> and it is done
            </>
          }
          description="Every change is a sentence. Motionile works out which scenes, narration and timing have to move, and shows you the new cut."
        />
        <ul aria-label="Example edits" className="mt-14 grid gap-5 sm:mt-20 lg:grid-cols-3">
          {edits.map((edit) => (
            <li
              key={edit.ask}
              className="flex flex-col gap-8 rounded-3xl border border-foreground/10 bg-surface p-6 sm:p-7"
            >
              <p className="flex items-center justify-between gap-3 rounded-full border border-foreground/15 bg-ink py-2 pr-2 pl-5 text-sm">
                {edit.ask}
                <span
                  aria-hidden="true"
                  className="grid size-8 shrink-0 place-items-center rounded-full bg-hot text-brand-foreground"
                >
                  <ArrowUpIcon className="size-4" strokeWidth={2.5} />
                </span>
              </p>
              <div aria-hidden="true" className="flex min-h-32 flex-1 flex-col justify-center">
                {edit.demo}
              </div>
              <p className="text-subtle-foreground">{edit.result}</p>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
