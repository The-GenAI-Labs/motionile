import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";
import { HoverVideo } from "@/features/marketing/components/hover-video";

const audiences = [
  {
    title: "Educators",
    description: "Turn a lesson into a short, narrated explainer students can replay.",
    example: "How waves interfere · Physics",
    clip: "wave-interference",
  },
  {
    title: "Developers and DevRel",
    description: "Explain an API, a release or an architecture without opening an editor.",
    example: "How recursion works · Programming",
    clip: "recursion",
  },
  {
    title: "Marketers",
    description: "Ship feature highlights, launches and tips in every aspect ratio at once.",
    example: "How light becomes colour · Physics",
    clip: "light-and-colour",
  },
  {
    title: "Founders and teams",
    description: "Keep customers and colleagues up to date with a video a week, not a studio.",
    example: "The Game of Life · Computer science",
    clip: "cellular-automata",
  },
] as const;

export function AudienceClips() {
  return (
    <section
      id="audiences"
      aria-labelledby="audience-title"
      className="chapter-6 overflow-hidden py-20 sm:py-28"
    >
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="audience-title"
          label="Scene 06 · Who it is for"
          title={
            <>
              Made for creators who <Mark tone="[--mark:var(--tint-sun)]">rely on clarity</Mark>
            </>
          }
          description="Anyone who explains things for a living, and would rather spend the time on the idea than on the edit."
        />
        <ul
          aria-label="Audiences"
          className="mt-14 grid gap-4 sm:mt-20 sm:grid-cols-2 lg:grid-cols-4"
        >
          {audiences.map((audience) => (
            <li
              key={audience.title}
              className="flex flex-col overflow-hidden rounded-2xl border border-foreground/15 bg-surface"
            >
              <HoverVideo
                src={`/videos/gallery/${audience.clip}.mp4`}
                poster={`/images/gallery/${audience.clip}.webp`}
                className="theme-night relative aspect-[4/5] overflow-hidden bg-background text-foreground"
                videoClassName="size-full object-cover"
              >
                <span className="absolute bottom-3 left-3 rounded-md bg-background/80 px-2 py-1 font-mono text-[0.6875rem]">
                  {audience.example}
                </span>
              </HoverVideo>
              <div className="flex flex-col gap-2 p-5">
                <h3 className="text-lg font-semibold tracking-tight">{audience.title}</h3>
                <p className="text-sm text-subtle-foreground">{audience.description}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
