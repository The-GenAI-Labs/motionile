import { showcaseCategories } from "@/config/showcase";
import { LandingHeading, Serif } from "@/features/marketing/components/landing-heading";

export function TopicShowcase() {
  return (
    <section aria-labelledby="categories-title" className="relative py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <LandingHeading
          id="categories-title"
          label="Explain anything"
          title={
            <>
              Start from a catalog, or <Serif>ask anything</Serif>
            </>
          }
          description="Curated categories and topics to get going, and room for any question you can type."
        />
        <ul
          aria-label="Categories"
          className="mt-14 grid gap-4 sm:mt-20 sm:grid-cols-2 sm:gap-5 lg:grid-cols-3"
        >
          {showcaseCategories.map((category) => (
            <li
              key={category.slug}
              className="group flex flex-col gap-3 rounded-[1.75rem] border border-foreground/10 bg-surface/70 p-7 transition-colors duration-300 hover:border-cobalt-bright/60 hover:bg-cobalt-deep/60"
            >
              <h3 className="text-2xl font-medium tracking-[-0.03em]">{category.name}</h3>
              <p className="text-subtle-foreground">{category.description}</p>
              <ul
                aria-label={`${category.name} sample topics`}
                className="mt-auto flex flex-wrap gap-2 pt-4"
              >
                {category.sampleTopics.map((topic) => (
                  <li
                    key={topic}
                    className="rounded-full border border-foreground/15 bg-ink/50 px-3 py-1.5 text-xs text-subtle-foreground"
                  >
                    {topic}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
