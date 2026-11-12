import { CheckIcon, MicIcon, MusicIcon, SparklesIcon } from "lucide-react";

import { studioPreview } from "@/config/gallery";
import { HoverVideo } from "@/features/marketing/components/hover-video";

const scenes = [
  { title: "Hook", seconds: "0:06" },
  { title: "The idea", seconds: "0:14" },
  { title: "Worked example", seconds: "0:18" },
  { title: "Recap", seconds: "0:08" },
] as const;

const narrationBars = [
  36, 58, 44, 72, 50, 64, 30, 80, 56, 42, 68, 48, 76, 38, 60, 52, 70, 34, 62, 46, 74, 40, 66, 54,
  28, 58, 44, 70, 50, 36,
] as const;

const visualBlocks = ["w-[22%]", "w-[30%]", "w-[28%]", "w-[20%]"] as const;

export function StudioPreview() {
  return (
    <figure className="scroll-tilt relative mx-auto w-full max-w-6xl">
      <div
        aria-hidden="true"
        className="glow-pulse absolute -inset-x-10 -top-10 bottom-10 -z-10 rounded-[3rem] bg-brand/25 blur-3xl"
      />
      <div className="overflow-hidden rounded-2xl border border-foreground/15 bg-surface/80 shadow-2xl shadow-brand/10 backdrop-blur">
        <div className="flex items-center justify-between border-b border-foreground/10 px-4 py-3">
          <div aria-hidden="true" className="flex gap-1.5">
            <span className="size-2.5 rounded-full bg-foreground/20" />
            <span className="size-2.5 rounded-full bg-foreground/20" />
            <span className="size-2.5 rounded-full bg-brand" />
          </div>
          <p className="font-mono text-xs text-muted-foreground">How waves interfere · 0:46</p>
          <p className="hidden items-center gap-1.5 rounded-full bg-brand/15 px-2.5 py-1 text-xs text-brand sm:flex">
            <SparklesIcon aria-hidden="true" className="size-3" />
            Storyboard approved
          </p>
        </div>
        <div className="grid md:grid-cols-[13rem_1fr]">
          <ol
            aria-label="Scenes"
            className="hidden flex-col gap-2 border-r border-foreground/10 p-3 md:flex"
          >
            {scenes.map((scene, index) => (
              <li
                key={scene.title}
                className={
                  index === 1
                    ? "flex items-center justify-between rounded-lg border border-brand/40 bg-brand/10 px-3 py-2.5 text-sm"
                    : "flex items-center justify-between rounded-lg border border-foreground/10 px-3 py-2.5 text-sm text-subtle-foreground"
                }
              >
                <span>
                  <span className="mr-2 font-mono text-xs text-muted-foreground">0{index + 1}</span>
                  {scene.title}
                </span>
                <span className="font-mono text-xs text-muted-foreground">{scene.seconds}</span>
              </li>
            ))}
          </ol>
          <div className="flex flex-col gap-3 p-3">
            <HoverVideo
              src={studioPreview.video}
              poster={studioPreview.poster}
              playInView
              className="relative aspect-video overflow-hidden rounded-xl bg-ink"
              videoClassName="size-full object-cover"
            >
              <div className="absolute inset-x-3 bottom-3 flex flex-wrap gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-ink/70 px-2.5 py-1 text-xs backdrop-blur">
                  <MicIcon aria-hidden="true" className="size-3 text-brand" />
                  Narration ready
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-full bg-ink/70 px-2.5 py-1 text-xs backdrop-blur">
                  <CheckIcon aria-hidden="true" className="size-3 text-brand" />
                  16:9 · 9:16 · 1:1
                </span>
              </div>
            </HoverVideo>
            <div
              aria-hidden="true"
              className="relative flex flex-col gap-2 rounded-xl bg-ink/60 p-3"
            >
              <div className="flex h-8 items-center justify-between gap-[3px]">
                {narrationBars.map((height, index) => (
                  <span
                    key={index}
                    style={{ height: `${String(height)}%` }}
                    className="w-1 rounded-full bg-brand/70"
                  />
                ))}
              </div>
              <div className="flex h-6 gap-1">
                {visualBlocks.map((width, index) => (
                  <span
                    key={width}
                    className={`${width} rounded-md ${index === 1 ? "bg-brand/40" : "bg-foreground/10"}`}
                  />
                ))}
              </div>
              <div className="flex h-5 items-center gap-2 rounded-md bg-foreground/5 px-2 text-[0.625rem] text-muted-foreground">
                <MusicIcon className="size-3" />
                Licensed music bed
              </div>
              <span className="playhead absolute top-1 bottom-1 left-1/3 w-0.5 rounded-full bg-brand shadow-[0_0_12px] shadow-brand" />
            </div>
          </div>
        </div>
      </div>
      <figcaption className="sr-only">
        Preview of the Motionile studio: a storyboard of scenes, the rendered video and its
        narration, visuals and music on one timeline.
      </figcaption>
    </figure>
  );
}
