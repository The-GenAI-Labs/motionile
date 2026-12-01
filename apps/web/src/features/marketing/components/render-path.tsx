import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";
import { platformList } from "@/features/publishing/platforms";

const steps = [
  {
    title: "Topic",
    description: "Pick a topic from the catalog or ask any question in your own words.",
  },
  {
    title: "Storyboard",
    description:
      "Motionile plans every scene. Review, edit and approve the storyboard before anything renders.",
  },
  {
    title: "Narration",
    description:
      "Each scene gets natural narration first, so the visuals are timed to the real audio.",
  },
  {
    title: "Video",
    description:
      "Scenes become smooth animations, rendered to video in 16:9, 9:16 and 1:1, ready to publish.",
  },
] as const;

const facts = [
  { value: "10 s to 2 min", label: "Video length" },
  { value: "11", label: "Video types" },
  { value: "3", label: "Aspect ratios" },
  { value: String(platformList.length), label: "Publishing channels" },
] as const;

export function RenderPath() {
  return (
    <section id="how-it-works" aria-labelledby="how-title" className="py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="how-title"
          label="How it works"
          title={
            <>
              From a question to a <Mark>finished video</Mark>
            </>
          }
          description="Four steps, and you stay in control of every one."
        />
        <ol aria-label="Steps" className="mt-14 grid gap-4 sm:mt-20 md:grid-cols-2 lg:grid-cols-4">
          {steps.map((step, index) => (
            <li
              key={step.title}
              className="flex flex-col gap-4 rounded-2xl border border-foreground/15 bg-surface p-5"
            >
              <div className="flex items-center justify-between font-mono text-xs text-muted-foreground">
                <span>Step {index + 1}</span>
                <span>
                  {index * 25}% to {(index + 1) * 25}%
                </span>
              </div>
              <div
                aria-hidden="true"
                className="h-1.5 overflow-hidden rounded-full bg-foreground/10"
              >
                <span className="scroll-grow-x block h-full rounded-full bg-tint-lime" />
              </div>
              <h3 className="text-lg font-semibold tracking-tight">{step.title}</h3>
              <p className="text-sm text-subtle-foreground">{step.description}</p>
            </li>
          ))}
        </ol>
        <dl className="mt-10 grid grid-cols-2 border-y border-foreground/15 lg:grid-cols-4">
          {facts.map((fact) => (
            <div
              key={fact.label}
              className="flex flex-col-reverse gap-2 border-foreground/15 py-6 pr-4 even:pl-4 lg:border-l lg:pl-6 lg:first:border-l-0 lg:first:pl-0 lg:even:pl-6"
            >
              <dt className="text-sm text-subtle-foreground">{fact.label}</dt>
              <dd className="type-display text-[clamp(2rem,3.6vw,3.25rem)] tabular-nums">
                {fact.value}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
