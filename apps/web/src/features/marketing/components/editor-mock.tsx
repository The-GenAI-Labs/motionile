import {
  ArrowUpIcon,
  CaptionsIcon,
  CheckIcon,
  CopyIcon,
  EyeIcon,
  FilmIcon,
  LoaderCircleIcon,
  LockIcon,
  MagnetIcon,
  MicIcon,
  Music2Icon,
  PaperclipIcon,
  PauseIcon,
  Redo2Icon,
  ScissorsIcon,
  ShapesIcon,
  SkipBackIcon,
  SkipForwardIcon,
  SparklesIcon,
  TypeIcon,
  Undo2Icon,
  Volume2Icon,
} from "lucide-react";
import Image from "next/image";
import type { ReactNode } from "react";

const footballMatch = { src: "/images/hero/football-match.webp", width: 1013, height: 801 };

const mediaCrops = [
  "object-[20%_50%]",
  "object-[70%_40%]",
  "object-[45%_70%]",
  "object-[85%_60%]",
  "object-[10%_30%]",
  "object-[55%_20%]",
  "object-[35%_85%]",
  "object-[95%_25%]",
] as const;

const filmstripFrames = [
  "object-[15%_50%]",
  "object-[30%_50%]",
  "object-[45%_50%]",
  "object-[60%_50%]",
  "object-[75%_50%]",
  "object-[90%_50%]",
] as const;

const markers = [
  { at: "left-[12%]", tone: "bg-clip-violet" },
  { at: "left-[31%]", tone: "bg-tint-lime" },
  { at: "left-[52%]", tone: "bg-clip-teal" },
  { at: "left-[68%]", tone: "bg-clip-pink" },
  { at: "left-[86%]", tone: "bg-clip-amber" },
] as const;

const rulerMarks = [
  "00:00",
  "00:05",
  "00:10",
  "00:15",
  "00:20",
  "00:25",
  "00:30",
  "00:35",
] as const;

const narrationWave = [
  30, 58, 44, 72, 50, 86, 38, 66, 54, 90, 46, 62, 34, 78, 48, 70, 40, 88, 56, 36, 68, 46, 80, 40,
  64, 52, 76, 44, 60, 32, 72, 50, 84, 42, 66, 54, 92, 38, 62, 46, 78, 50, 70, 36, 82, 48, 58, 42,
] as const;

const musicWave = [
  22, 30, 26, 34, 28, 38, 24, 32, 30, 36, 26, 34, 22, 30, 28, 38, 24, 34, 30, 26, 36, 28, 32, 24,
  30, 34, 26, 38, 28, 32, 24, 36, 30, 28, 34, 26,
] as const;

const captionBlocks = [
  "w-[9%]",
  "w-[6%]",
  "w-[11%]",
  "w-[7%]",
  "w-[10%]",
  "w-[8%]",
  "w-[12%]",
  "w-[7%]",
] as const;

const agentSteps = [
  "Wrote a 5-scene storyboard",
  "Recorded the commentary",
  "Circled the plant foot on the freeze frame",
] as const;

const userBubbleClassName =
  "chat-step ml-auto max-w-[94%] rounded-2xl rounded-br-md bg-tint-lime px-3.5 py-2.5 text-ink";

const replyClassName =
  "chat-step flex flex-col gap-2 rounded-2xl rounded-bl-md border border-foreground/10 bg-elevated px-3.5 py-3";

function ChatPanel() {
  return (
    <div className="order-last flex flex-col border-t border-foreground/10 lg:order-first lg:border-t-0 lg:border-r">
      <div className="flex items-center justify-between border-b border-foreground/10 px-4 py-3">
        <p className="flex items-center gap-2 text-xs font-medium">
          <span className="grid size-6 place-items-center rounded-md bg-tint-lime text-ink">
            <SparklesIcon className="size-3.5" />
          </span>
          Motionile assistant
        </p>
        <span className="size-2 rounded-full bg-tint-lime shadow-[0_0_0.75rem] shadow-tint-lime/70" />
      </div>
      <div className="flex flex-1 flex-col gap-3 p-3.5 text-[0.8125rem] leading-snug">
        <p className={`${userBubbleClassName} [--step-delay:0.4s]`}>
          Explain how to strike a ball with power in 30 seconds using this clip.
        </p>
        <ul className={`${replyClassName} [--step-delay:1.2s]`}>
          {agentSteps.map((step) => (
            <li key={step} className="flex items-start gap-2">
              <CheckIcon className="mt-0.5 size-3.5 shrink-0 text-tint-lime" />
              {step}
            </li>
          ))}
        </ul>
        <p className={`${userBubbleClassName} [--step-delay:2.2s]`}>
          Slow down the kick and add captions.
        </p>
        <ul className={`${replyClassName} [--step-delay:3s]`}>
          <li className="flex items-start gap-2">
            <CheckIcon className="mt-0.5 size-3.5 shrink-0 text-tint-lime" />
            Scene 3 now plays at half speed
          </li>
          <li className="flex items-start gap-2 text-subtle-foreground">
            <LoaderCircleIcon className="mt-0.5 size-3.5 shrink-0 animate-spin text-tint-lime motion-reduce:animate-none" />
            Writing captions
          </li>
          <li className="h-1 overflow-hidden rounded-full bg-foreground/10">
            <span className="render-progress block h-full rounded-full bg-tint-lime" />
          </li>
        </ul>
      </div>
      <div className="m-3 mt-0 rounded-2xl border border-foreground/15 bg-elevated p-3">
        <p className="text-[0.8125rem] text-muted-foreground">Ask for a change…</p>
        <div className="mt-3 flex items-center justify-between text-muted-foreground">
          <span className="flex gap-2.5">
            <PaperclipIcon className="size-4" />
            <MicIcon className="size-4" />
          </span>
          <span className="grid size-7 place-items-center rounded-full bg-tint-lime text-ink">
            <ArrowUpIcon className="size-4" strokeWidth={2.5} />
          </span>
        </div>
      </div>
    </div>
  );
}

function Preview() {
  return (
    <div className="flex min-w-0 flex-col gap-2.5">
      <div className="relative aspect-video overflow-hidden rounded-lg bg-surface">
        <Image
          {...footballMatch}
          alt=""
          preload
          sizes="(min-width: 80rem) 46rem, (min-width: 64rem) 60vw, 95vw"
          className="preview-drift size-full origin-[16%_82%] object-cover object-[50%_100%]"
        />
        <span className="focus-ring absolute top-[82%] left-[16%] aspect-square w-[18%] -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-dashed border-tint-lime shadow-[0_0_1.5rem] shadow-tint-lime/60" />
        <span className="focus-label absolute top-[56%] left-[4%] rounded-md bg-tint-lime px-2 py-1 text-[0.625rem] font-semibold text-ink sm:text-xs">
          Plant foot beside the ball
        </span>
        <p className="absolute top-[5%] left-[4%] flex items-center gap-1.5 rounded-full bg-ink/70 px-2.5 py-1 font-mono text-[0.625rem] backdrop-blur-sm">
          <span className="size-1.5 rounded-full bg-clip-pink" />
          Scene 3 of 5
        </p>
        <p className="absolute right-[4%] bottom-[7%] left-[38%] text-right">
          <span className="rounded-md bg-ink/80 px-2.5 py-1 text-[0.6875rem] backdrop-blur-sm sm:text-sm">
            Strike <span className="text-tint-lime">through the centre</span>
          </span>
        </p>
      </div>
      <div className="relative h-1.5 rounded-full bg-foreground/10">
        <span className="absolute inset-y-0 left-0 w-[38%] rounded-full bg-foreground/60" />
        {markers.map((marker) => (
          <span
            key={marker.at}
            className={`absolute top-1/2 size-1.5 -translate-y-1/2 rounded-full ${marker.at} ${marker.tone}`}
          />
        ))}
      </div>
      <div className="flex items-center justify-between text-muted-foreground">
        <span className="font-mono text-[0.6875rem]">00:11.24</span>
        <span className="flex items-center gap-3.5">
          <SkipBackIcon className="size-3.5" />
          <span className="grid size-7 place-items-center rounded-full bg-foreground text-background">
            <PauseIcon className="size-3.5" />
          </span>
          <SkipForwardIcon className="size-3.5" />
        </span>
        <span className="flex items-center gap-2">
          <Volume2Icon className="size-3.5" />
          <span className="h-1 w-12 rounded-full bg-foreground/15">
            <span className="block h-full w-2/3 rounded-full bg-tint-lime" />
          </span>
        </span>
      </div>
    </div>
  );
}

function MediaBin() {
  return (
    <div className="hidden flex-col gap-2.5 border-l border-foreground/10 pl-3 xl:flex">
      <p className="flex items-center justify-between text-[0.6875rem] font-medium">
        Project media
        <span className="font-mono text-muted-foreground">8</span>
      </p>
      <ul className="grid grid-cols-2 gap-1.5">
        {mediaCrops.map((crop, index) => (
          <li
            key={crop}
            className={`relative aspect-[4/3] overflow-hidden rounded-md ${index === 1 ? "ring-2 ring-tint-lime" : ""}`}
          >
            <Image
              {...footballMatch}
              alt=""
              sizes="5rem"
              className={`size-full scale-150 object-cover ${crop}`}
            />
            <span className="absolute right-1 bottom-1 rounded bg-ink/75 px-1 font-mono text-[0.5rem]">
              0:{String(index + 3).padStart(2, "0")}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Filmstrip() {
  return (
    <span className="flex h-full overflow-hidden rounded-md">
      {filmstripFrames.map((frame) => (
        <span key={frame} className="relative h-full min-w-0 flex-1">
          <Image
            {...footballMatch}
            alt=""
            sizes="4rem"
            className={`size-full object-cover ${frame}`}
          />
        </span>
      ))}
    </span>
  );
}

const trackHeadClassName =
  "flex w-11 shrink-0 items-center justify-center gap-1.5 border-r border-foreground/10 text-muted-foreground sm:w-24 sm:justify-start sm:px-3";

function Track({
  icon,
  label,
  height,
  children,
}: {
  icon: ReactNode;
  label: string;
  height: string;
  children: ReactNode;
}) {
  return (
    <div className="flex border-b border-foreground/[0.06]">
      <span className={trackHeadClassName}>
        {icon}
        <span className="hidden text-[0.625rem] sm:inline">{label}</span>
      </span>
      <div className={`relative flex-1 px-2 py-1 ${height}`}>{children}</div>
    </div>
  );
}

function Timeline() {
  return (
    <div className="border-t border-foreground/10">
      <div className="flex items-center justify-between gap-3 border-b border-foreground/10 px-3 py-2 text-muted-foreground">
        <span className="flex items-center gap-3">
          <Undo2Icon className="size-3.5" />
          <Redo2Icon className="size-3.5" />
          <span className="h-4 w-px bg-foreground/15" />
          <ScissorsIcon className="size-3.5 text-foreground" />
          <CopyIcon className="size-3.5" />
          <TypeIcon className="size-3.5" />
          <MagnetIcon className="size-3.5 text-tint-lime" />
        </span>
        <span className="flex items-center gap-2 font-mono text-[0.625rem]">
          Zoom
          <span className="relative h-1 w-16 rounded-full bg-foreground/15">
            <span className="absolute top-1/2 left-[45%] size-2.5 -translate-y-1/2 rounded-full bg-foreground" />
          </span>
        </span>
      </div>
      <div className="relative">
        <div className="flex border-b border-foreground/10">
          <span className="flex w-11 shrink-0 items-center border-r border-foreground/10 px-2 font-mono text-[0.625rem] font-semibold text-tint-lime sm:w-24 sm:px-3 sm:text-xs">
            00:11:24
          </span>
          <p className="flex flex-1 justify-between overflow-hidden px-2 py-1.5 font-mono text-[0.5625rem] text-muted-foreground">
            {rulerMarks.map((mark, index) => (
              <span key={mark} className={index % 2 === 1 ? "hidden sm:inline" : ""}>
                {mark}
              </span>
            ))}
          </p>
        </div>
        <Track icon={<FilmIcon className="size-3" />} label="Video 1" height="h-10">
          <span className="absolute inset-y-1 left-2 w-[44%]">
            <Filmstrip />
          </span>
          <span className="absolute inset-y-1 left-[47%] w-[28%] opacity-80">
            <Filmstrip />
          </span>
        </Track>
        <Track icon={<FilmIcon className="size-3" />} label="Replay" height="h-10">
          <span className="absolute inset-y-1 left-[30%] w-[30%] rounded-md ring-2 ring-tint-lime">
            <Filmstrip />
            <span className="absolute inset-y-0 left-0 w-1.5 rounded-l-md bg-tint-lime" />
            <span className="absolute inset-y-0 right-0 w-1.5 rounded-r-md bg-tint-lime" />
          </span>
        </Track>
        <Track icon={<ShapesIcon className="size-3" />} label="Graphics" height="h-8">
          <span className="absolute inset-y-1 left-[36%] flex w-[22%] items-center rounded-md bg-clip-violet/80 px-2 text-[0.5625rem] font-medium whitespace-nowrap text-ink">
            <span className="truncate">Plant foot ring</span>
          </span>
          <span className="absolute inset-y-1 left-[62%] flex w-[16%] items-center rounded-md bg-clip-teal/80 px-2 text-[0.5625rem] font-medium whitespace-nowrap text-ink">
            <span className="truncate">Arrow</span>
          </span>
        </Track>
        <Track icon={<CaptionsIcon className="size-3" />} label="Captions" height="h-7">
          <span className="absolute inset-x-2 inset-y-1.5 flex gap-1">
            {captionBlocks.map((width, index) => (
              <span key={index} className={`${width} rounded-sm bg-foreground/20`} />
            ))}
          </span>
        </Track>
        <Track icon={<MicIcon className="size-3" />} label="Commentary" height="h-9">
          <span className="absolute inset-x-2 inset-y-1 flex items-center justify-between rounded-md bg-clip-teal/10 px-1.5">
            {narrationWave.map((height, index) => (
              <span
                key={index}
                style={{ height: `${String(height)}%` }}
                className="w-[2px] rounded-full bg-clip-teal"
              />
            ))}
          </span>
        </Track>
        <Track icon={<Music2Icon className="size-3" />} label="Music" height="h-8">
          <span className="absolute inset-x-2 inset-y-1 flex items-center justify-between rounded-md bg-clip-amber/10 px-1.5">
            {musicWave.map((height, index) => (
              <span
                key={index}
                style={{ height: `${String(height)}%` }}
                className="w-[2px] rounded-full bg-clip-amber/80"
              />
            ))}
          </span>
        </Track>
        <div className="pointer-events-none absolute inset-y-0 right-2 left-[3.25rem] sm:left-[6.5rem]">
          <span className="playhead absolute inset-y-0 left-[38%] w-px bg-foreground">
            <span className="absolute -top-px left-1/2 h-3 w-3 -translate-x-1/2 rounded-b-full bg-tint-lime" />
          </span>
        </div>
      </div>
    </div>
  );
}

export function EditorMock() {
  return (
    <figure className="theme-night editor-shadow overflow-hidden rounded-[1.25rem] border border-foreground/10 bg-ink text-left text-foreground">
      <div aria-hidden="true" className="grid lg:grid-cols-[minmax(0,1fr)_minmax(0,3fr)]">
        <ChatPanel />
        <div className="flex min-w-0 flex-col">
          <div className="flex items-center justify-between gap-3 border-b border-foreground/10 px-3 py-2.5 sm:px-4">
            <div className="flex min-w-0 items-center gap-3">
              <span className="hidden gap-1.5 sm:flex">
                <span className="size-2.5 rounded-full bg-foreground/20" />
                <span className="size-2.5 rounded-full bg-foreground/20" />
                <span className="size-2.5 rounded-full bg-foreground/20" />
              </span>
              <p className="truncate text-xs text-subtle-foreground">
                How to strike a ball with power
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span className="hidden items-center gap-1.5 text-[0.6875rem] text-muted-foreground md:flex">
                <EyeIcon className="size-3.5" />
                <LockIcon className="size-3.5" />
              </span>
              <p className="hidden rounded-full border border-foreground/10 p-0.5 font-mono text-[0.625rem] sm:flex">
                <span className="rounded-full bg-foreground px-2 py-0.5 text-background">16:9</span>
                <span className="px-2 py-0.5 text-muted-foreground">9:16</span>
                <span className="px-2 py-0.5 text-muted-foreground">1:1</span>
              </p>
              <p className="rounded-full bg-tint-lime px-3.5 py-1.5 text-xs font-semibold text-ink">
                Export
              </p>
            </div>
          </div>
          <div className="grid gap-3 p-3 xl:grid-cols-[minmax(0,1fr)_10.5rem]">
            <Preview />
            <MediaBin />
          </div>
          <Timeline />
        </div>
      </div>
      <figcaption className="sr-only">
        The Motionile editor: a chat on the left where you ask for changes, and the editor on the
        right with the video preview, project media and a timeline of video, graphics, captions,
        commentary and music.
      </figcaption>
    </figure>
  );
}
