import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";
import { StoryboardCut } from "@/features/marketing/components/storyboard-cut";

export function StoryboardSection() {
  return (
    <section
      id="storyboard"
      aria-labelledby="storyboard-title"
      className="chapter-3 bg-surface py-20 sm:py-28"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="storyboard-title"
          label="Scene 03 · Storyboard"
          title={
            <>
              Edit the words. The video <Mark tone="[--mark:var(--tint-lilac)]">follows.</Mark>
            </>
          }
          description="Every scene is linked to its line of narration. Drop a line and its scene leaves the cut. The clips here are real Motionile renders."
        />
        <div className="mt-12 sm:mt-16">
          <StoryboardCut />
        </div>
      </div>
    </section>
  );
}
