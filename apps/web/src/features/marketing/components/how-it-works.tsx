import { Accent, SectionHeading } from "@/features/marketing/components/section-heading";

export const landingSteps = [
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

export function HowItWorks() {
  return (
    <section
      id="how-it-works"
      aria-labelledby="how-it-works-title"
      className="relative scroll-mt-20 border-t border-foreground/10 py-20 sm:py-28"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <SectionHeading
          id="how-it-works-title"
          eyebrow="How it works"
          title={
            <>
              From a question to a <Accent>finished video</Accent>
            </>
          }
          description="Four steps, and you stay in control of every one."
        />
        <div className="relative mt-16">
          <div
            aria-hidden="true"
            className="absolute top-6 right-0 left-0 hidden h-px bg-foreground/10 lg:block"
          >
            <div className="scroll-grow-x h-full bg-gradient-to-r from-brand via-brand-strong to-brand" />
          </div>
          <ol aria-label="Steps" className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {landingSteps.map((step, index) => (
              <li key={step.title} className="scroll-reveal relative flex flex-col gap-4">
                <span className="relative grid size-12 place-items-center rounded-full border border-brand/40 bg-ink font-mono text-sm text-brand shadow-lg shadow-brand/20">
                  0{index + 1}
                </span>
                <h3 className="text-2xl font-semibold tracking-tight">{step.title}</h3>
                <p className="text-subtle-foreground">{step.description}</p>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  );
}
