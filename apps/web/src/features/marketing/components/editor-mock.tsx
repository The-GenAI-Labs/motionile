import {
  ArrowUpIcon,
  CheckIcon,
  GlobeIcon,
  LoaderCircleIcon,
  LockIcon,
  PauseIcon,
  ServerIcon,
  SparklesIcon,
  Volume2Icon,
} from "lucide-react";

const sceneClips = [
  { title: "Hook", width: "w-[13%]", tone: "bg-clip-violet" },
  { title: "The problem", width: "w-[20%]", tone: "bg-clip-teal" },
  { title: "The handshake", width: "w-[27%]", tone: "bg-clip-amber" },
  { title: "The padlock", width: "w-[22%]", tone: "bg-clip-pink" },
  { title: "Recap", width: "w-[18%]", tone: "bg-hot" },
] as const;

const waveform = [
  34, 62, 46, 78, 54, 88, 40, 70, 58, 92, 48, 66, 36, 82, 52, 74, 44, 90, 60, 38, 72, 50, 84, 42,
  68, 56, 80, 46, 64, 34, 76, 52, 88, 44, 70, 58, 94, 40, 66, 48, 82, 54, 72, 38, 86, 50, 62, 44,
  78, 56, 90, 42, 68, 52, 80, 36, 74, 48, 64, 58,
] as const;

const captionBlocks = [
  "w-[7%]",
  "w-[5%]",
  "w-[9%]",
  "w-[6%]",
  "w-[8%]",
  "w-[10%]",
  "w-[6%]",
  "w-[9%]",
  "w-[7%]",
  "w-[8%]",
  "w-[6%]",
  "w-[7%]",
] as const;

const rulerMarks = ["0:00", "0:10", "0:20", "0:30", "0:40"] as const;

const aspects = ["16:9", "9:16", "1:1"] as const;

const agentSteps = [
  "Wrote a 5-scene storyboard",
  "Recorded the narration",
  "Animated every scene",
] as const;

const inspectorRows = [
  { label: "Voice", value: "Aria, warm" },
  { label: "Music", value: "Soft pulse" },
  { label: "Captions", value: "On" },
  { label: "Length", value: "0:12" },
] as const;

const brandSwatches = ["bg-clip-violet", "bg-hot", "bg-foreground", "bg-clip-teal"] as const;

const bubbleClassName =
  "chat-step ml-auto max-w-[92%] rounded-2xl rounded-br-md bg-foreground px-3.5 py-2.5 text-background";

const replyClassName =
  "chat-step flex flex-col gap-2 rounded-2xl rounded-bl-md border border-foreground/10 bg-surface px-3.5 py-3";

function AssistantPanel() {
  return (
    <div className="hidden flex-col border-r border-foreground/10 lg:flex">
      <p className="flex items-center gap-2 border-b border-foreground/10 px-4 py-3 text-xs font-medium">
        <SparklesIcon className="size-3.5 text-hot" />
        Assistant
      </p>
      <div className="flex flex-1 flex-col gap-3 p-4 text-[0.8125rem] leading-snug">
        <p className={`${bubbleClassName} [--step-delay:0.3s]`}>
          Make a 45 second explainer on how HTTPS keeps you safe.
        </p>
        <ul className={`${replyClassName} [--step-delay:1.1s]`}>
          {agentSteps.map((step) => (
            <li key={step} className="flex items-center gap-2">
              <CheckIcon className="size-3.5 shrink-0 text-clip-teal" />
              {step}
            </li>
          ))}
          <li className="flex items-center gap-2 text-subtle-foreground">
            <LoaderCircleIcon className="size-3.5 shrink-0 animate-spin text-hot motion-reduce:animate-none" />
            Rendering three aspect ratios
          </li>
          <li className="h-1 overflow-hidden rounded-full bg-foreground/10">
            <span className="render-progress block h-full rounded-full bg-hot" />
          </li>
        </ul>
        <p className={`${bubbleClassName} [--step-delay:2.1s]`}>
          Make the hook punchier and use my brand colours.
        </p>
        <ul className={`${replyClassName} [--step-delay:2.9s]`}>
          <li className="flex items-center gap-2">
            <CheckIcon className="size-3.5 shrink-0 text-clip-teal" />
            Rewrote scene 1
          </li>
          <li className="flex items-center gap-2">
            <CheckIcon className="size-3.5 shrink-0 text-clip-teal" />
            Applied your brand kit
          </li>
        </ul>
      </div>
      <p className="m-3 mt-0 flex items-center justify-between rounded-full border border-foreground/15 bg-surface py-1.5 pr-1.5 pl-4 text-[0.8125rem] text-muted-foreground">
        Ask for a change
        <span className="grid size-7 place-items-center rounded-full bg-hot text-brand-foreground">
          <ArrowUpIcon className="size-4" strokeWidth={2.5} />
        </span>
      </p>
    </div>
  );
}

function SceneCanvas() {
  return (
    <div className="relative flex aspect-video flex-col items-center justify-center gap-[7%] overflow-hidden rounded-xl border border-foreground/10 bg-surface">
      <p className="absolute top-[6%] left-[5%] rounded-full bg-foreground/10 px-2.5 py-1 text-[0.6875rem]">
        Scene 3, The handshake
      </p>
      <div className="flex w-[78%] items-center">
        <span className="flex flex-col items-center gap-2 rounded-2xl border border-clip-teal/60 bg-clip-teal/15 px-[4%] py-[3%] text-xs">
          <GlobeIcon className="size-7 text-clip-teal sm:size-9" />
          Browser
        </span>
        <span className="relative mx-2 h-px flex-1 bg-foreground/25">
          <span className="packet absolute top-1/2 size-2 -translate-y-1/2 rounded-full bg-clip-teal" />
          <span className="packet absolute top-1/2 size-2 -translate-y-1/2 rounded-full bg-clip-teal [--packet-delay:-1.2s]" />
        </span>
        <span className="grid size-14 shrink-0 place-items-center rounded-full bg-hot text-brand-foreground shadow-[0_0_3rem] shadow-hot/50 sm:size-20">
          <LockIcon className="size-6 sm:size-9" strokeWidth={2.25} />
        </span>
        <span className="relative mx-2 h-px flex-1 bg-foreground/25">
          <span className="packet absolute top-1/2 size-2 -translate-y-1/2 rounded-full bg-clip-amber [--packet-delay:-0.6s]" />
          <span className="packet absolute top-1/2 size-2 -translate-y-1/2 rounded-full bg-clip-amber [--packet-delay:-1.8s]" />
        </span>
        <span className="flex flex-col items-center gap-2 rounded-2xl border border-clip-amber/60 bg-clip-amber/15 px-[4%] py-[3%] text-xs">
          <ServerIcon className="size-7 text-clip-amber sm:size-9" />
          Server
        </span>
      </div>
      <p className="rounded-lg bg-ink/80 px-3 py-1.5 text-center text-xs sm:text-sm">
        Your browser and the server <span className="text-hot">agree on a secret key</span>
      </p>
    </div>
  );
}

function Inspector() {
  return (
    <div className="hidden flex-col border-l border-foreground/10 xl:flex">
      <p className="border-b border-foreground/10 px-4 py-3 text-xs font-medium">Scene 3</p>
      <dl className="flex flex-col gap-3 p-4 text-[0.8125rem]">
        {inspectorRows.map((row) => (
          <div
            key={row.label}
            className="flex items-center justify-between rounded-lg border border-foreground/10 bg-surface px-3 py-2"
          >
            <dt className="text-muted-foreground">{row.label}</dt>
            <dd>{row.value}</dd>
          </div>
        ))}
        <div className="flex flex-col gap-2.5 rounded-lg border border-foreground/10 bg-surface px-3 py-2.5">
          <dt className="text-muted-foreground">Brand</dt>
          <dd className="flex gap-1.5">
            {brandSwatches.map((swatch) => (
              <span key={swatch} className={`size-6 rounded-md ${swatch}`} />
            ))}
          </dd>
        </div>
      </dl>
    </div>
  );
}

const trackLabelClassName =
  "hidden w-24 shrink-0 items-center border-r border-foreground/10 px-4 text-[0.6875rem] text-muted-foreground sm:flex";

function Timeline() {
  return (
    <div className="relative border-t border-foreground/10">
      <div className="flex border-b border-foreground/10">
        <span className={trackLabelClassName} />
        <p className="flex flex-1 justify-between px-3 py-1.5 font-mono text-[0.625rem] text-muted-foreground">
          {rulerMarks.map((mark) => (
            <span key={mark}>{mark}</span>
          ))}
        </p>
      </div>
      <div className="flex">
        <span className={trackLabelClassName}>Scenes</span>
        <div className="flex h-11 flex-1 gap-1 px-3 py-1.5">
          {sceneClips.map((clip) => (
            <span
              key={clip.title}
              className={`${clip.width} ${clip.tone} flex items-center overflow-hidden rounded-md px-2 text-[0.6875rem] font-medium whitespace-nowrap text-brand-foreground`}
            >
              <span className="truncate">{clip.title}</span>
            </span>
          ))}
        </div>
      </div>
      <div className="flex">
        <span className={trackLabelClassName}>Narration</span>
        <div className="flex h-10 flex-1 items-center justify-between px-3 py-1.5">
          {waveform.map((height, index) => (
            <span
              key={index}
              style={{ height: `${String(height)}%` }}
              className="w-[3px] rounded-full bg-foreground/55"
            />
          ))}
        </div>
      </div>
      <div className="flex">
        <span className={trackLabelClassName}>Captions</span>
        <div className="flex h-7 flex-1 gap-1 px-3 py-1.5">
          {captionBlocks.map((width, index) => (
            <span key={index} className={`${width} rounded-sm bg-foreground/20`} />
          ))}
        </div>
      </div>
      <div className="flex">
        <span className={trackLabelClassName}>Music</span>
        <div className="flex h-8 flex-1 px-3 py-1.5">
          <span className="flex w-full items-center rounded-md bg-clip-violet/25 px-2 text-[0.625rem] text-clip-violet">
            Soft pulse
          </span>
        </div>
      </div>
      <div className="pointer-events-none absolute inset-y-0 right-3 left-3 sm:left-[6.75rem]">
        <span className="playhead absolute inset-y-0 left-[38%] w-px bg-hot">
          <span className="absolute top-0 left-1/2 h-2.5 w-3 -translate-x-1/2 rounded-b-sm bg-hot" />
        </span>
      </div>
    </div>
  );
}

export function EditorMock() {
  return (
    <figure className="theme-night editor-shadow overflow-hidden rounded-2xl border border-foreground/10 bg-ink text-left text-foreground">
      <div aria-hidden="true">
        <div className="flex items-center justify-between gap-4 border-b border-foreground/10 px-4 py-2.5">
          <div className="flex items-center gap-4">
            <div className="flex gap-1.5">
              <span className="size-2.5 rounded-full bg-foreground/20" />
              <span className="size-2.5 rounded-full bg-foreground/20" />
              <span className="size-2.5 rounded-full bg-foreground/20" />
            </div>
            <p className="truncate text-xs text-subtle-foreground">How HTTPS keeps you safe</p>
          </div>
          <p className="hidden rounded-full border border-foreground/10 p-0.5 font-mono text-[0.6875rem] sm:flex">
            {aspects.map((aspect, index) => (
              <span
                key={aspect}
                className={
                  index === 0
                    ? "rounded-full bg-foreground px-2.5 py-1 text-background"
                    : "px-2.5 py-1 text-muted-foreground"
                }
              >
                {aspect}
              </span>
            ))}
          </p>
          <p className="rounded-full bg-hot px-3.5 py-1.5 text-xs font-medium text-brand-foreground">
            Publish
          </p>
        </div>
        <div className="grid lg:grid-cols-[17.5rem_minmax(0,1fr)] xl:grid-cols-[17.5rem_minmax(0,1fr)_14rem]">
          <AssistantPanel />
          <div className="flex flex-col gap-3 p-3 sm:p-4">
            <SceneCanvas />
            <div className="flex items-center gap-3 text-muted-foreground">
              <PauseIcon className="size-4 text-foreground" />
              <span className="font-mono text-[0.6875rem]">0:18 / 0:46</span>
              <span className="h-1 flex-1 overflow-hidden rounded-full bg-foreground/15">
                <span className="block h-full w-[38%] rounded-full bg-foreground" />
              </span>
              <Volume2Icon className="size-4" />
            </div>
          </div>
          <Inspector />
        </div>
        <Timeline />
      </div>
      <figcaption className="sr-only">
        The Motionile editor: an assistant that takes instructions on the left, the video preview in
        the middle and a timeline of scenes, narration, captions and music below.
      </figcaption>
    </figure>
  );
}
