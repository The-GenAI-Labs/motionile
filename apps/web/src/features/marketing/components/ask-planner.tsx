"use client";

import { SparklesIcon } from "lucide-react";
import { type SyntheticEvent, useState } from "react";

import { formatClock, planStoryboard } from "@/features/marketing/lib/storyboard-plan";

const examples = [
  "How HTTPS keeps you safe, in 45 seconds",
  "Why the sky is blue, as a 30 second Short",
  "How database indexes work, square for LinkedIn",
] as const;

const sceneTints = ["bg-tint-lime", "bg-tint-lilac", "bg-tint-sky", "bg-tint-peach"] as const;

export function AskPlanner() {
  const [request, setRequest] = useState<string>(examples[0]);
  const [plan, setPlan] = useState(() => planStoryboard(examples[0]));

  const submit = (event: SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (request.trim().length > 0) {
      setPlan(planStoryboard(request));
    }
  };

  const pickExample = (example: string) => {
    setRequest(example);
    setPlan(planStoryboard(example));
  };

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
      <form
        onSubmit={submit}
        className="flex flex-col gap-4 rounded-3xl border border-foreground/15 bg-surface p-5 sm:p-7"
      >
        <label htmlFor="ask-request" className="font-mono text-xs text-muted-foreground">
          Ask for a video
        </label>
        <textarea
          id="ask-request"
          value={request}
          maxLength={200}
          rows={3}
          onChange={(event) => {
            setRequest(event.target.value);
          }}
          className="min-h-32 w-full resize-y rounded-2xl border border-foreground/15 bg-background px-4 py-3 text-lg leading-snug focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
        />
        <ul aria-label="Example requests" className="flex flex-wrap gap-2">
          {examples.map((example) => (
            <li key={example}>
              <button
                type="button"
                onClick={() => {
                  pickExample(example);
                }}
                className="rounded-full border border-foreground/15 px-3.5 py-2 text-left text-sm text-subtle-foreground transition-colors hover:border-foreground/40 hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
              >
                {example}
              </button>
            </li>
          ))}
        </ul>
        <button
          type="submit"
          className="mt-auto inline-flex h-11 items-center gap-2 self-start rounded-full bg-brand px-6 text-sm font-medium text-brand-foreground transition-colors hover:bg-brand-strong focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none"
        >
          <SparklesIcon aria-hidden="true" className="size-4" />
          Plan the storyboard
        </button>
      </form>
      <div
        aria-live="polite"
        className="flex flex-col rounded-3xl border border-foreground/15 bg-surface"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-foreground/15 px-5 py-4 sm:px-7">
          <h3 className="text-base font-semibold">Storyboard draft</h3>
          <ul
            aria-label="Plan details"
            className="flex flex-wrap gap-2 font-mono text-xs text-subtle-foreground"
          >
            <li className="rounded-md bg-tint-lime px-2 py-1 text-foreground">{plan.aspect}</li>
            <li className="rounded-md border border-foreground/15 px-2 py-1">
              {formatClock(plan.seconds)}
            </li>
            <li className="rounded-md border border-foreground/15 px-2 py-1">
              {plan.scenes.length} scenes
            </li>
          </ul>
        </div>
        <p className="px-5 pt-4 text-sm text-subtle-foreground sm:px-7">
          Topic: <span className="font-medium text-foreground">{plan.topic}</span>
        </p>
        <ol aria-label="Planned scenes" className="flex flex-col px-5 py-3 sm:px-7">
          {plan.scenes.map((scene, index) => (
            <li
              key={scene.name}
              className="grid grid-cols-[2rem_minmax(0,1fr)_auto] items-baseline gap-3 border-b border-foreground/10 py-3 last:border-b-0"
            >
              <span className="font-mono text-xs text-muted-foreground">
                {String(index + 1).padStart(2, "0")}
              </span>
              <span>
                <span className="block font-medium">{scene.name}</span>
                <span className="block text-sm text-subtle-foreground">{scene.purpose}</span>
              </span>
              <span className="font-mono text-xs text-subtle-foreground tabular-nums">
                {formatClock(scene.start)} to {formatClock(scene.start + scene.seconds)}
              </span>
            </li>
          ))}
        </ol>
        <div aria-hidden="true" className="flex h-3 gap-1 px-5 sm:px-7">
          {plan.scenes.map((scene, index) => (
            <span
              key={scene.name}
              style={{ flexGrow: scene.seconds }}
              className={`rounded-full ${sceneTints[index] ?? "bg-tint-lime"}`}
            />
          ))}
        </div>
        <p className="mt-auto px-5 py-4 text-xs text-muted-foreground sm:px-7">
          A preview of the plan&apos;s shape. Motionile writes the real storyboard and narration for
          your topic, and nothing renders until you approve it.
        </p>
      </div>
    </div>
  );
}
