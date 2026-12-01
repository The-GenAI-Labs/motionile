import { AskPlanner } from "@/features/marketing/components/ask-planner";
import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";

export function AskSection() {
  return (
    <section id="ask" aria-labelledby="ask-title" className="chapter-2 py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <p
          aria-hidden="true"
          className="scroll-reveal mb-10 flex items-center gap-4 font-mono text-sm text-subtle-foreground"
        >
          <span className="flex h-6 items-center gap-0.5">
            {[3, 5, 9, 6, 11, 7, 4, 8, 12, 6, 3, 7, 10, 5, 3].map((height, index) => (
              <span
                key={`${String(index)}-${String(height)}`}
                style={{ height: `${String(height * 2)}px` }}
                className="w-1 rounded-full bg-foreground/40"
              />
            ))}
          </span>
          “…so you just ask for the video you want.”
        </p>
        <ChapterHeading
          id="ask-title"
          label="Scene 02 · Ask"
          title={
            <>
              Describe it. <Mark>Done.</Mark>
            </>
          }
          description="Ask in your own words: the topic, the length, the shape. Motionile plans every scene before a single frame is drawn."
        />
        <div className="mt-12 sm:mt-16">
          <AskPlanner />
        </div>
      </div>
    </section>
  );
}
