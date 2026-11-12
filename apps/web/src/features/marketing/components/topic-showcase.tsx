import { showcaseCategories } from "@/config/showcase";
import { Accent, SectionHeading } from "@/features/marketing/components/section-heading";

export function TopicShowcase() {
  return (
    <section aria-labelledby="categories-title" className="relative overflow-hidden py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <SectionHeading
          id="categories-title"
          eyebrow="Explain anything"
          title={
            <>
              Start from a catalog, or <Accent>ask anything</Accent>
            </>
          }
          description="Curated categories and topics to get going, and room for any question you can type."
        />
        <ul aria-label="Categories" className="mt-16 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {showcaseCategories.map((category) => (
            <li
              key={category.slug}
              className="scroll-reveal flex flex-col gap-3 rounded-2xl border border-foreground/10 bg-surface/40 p-6 transition-colors hover:border-brand/40"
            >
              <h3 className="text-lg font-semibold tracking-tight">{category.name}</h3>
              <p className="text-sm text-subtle-foreground">{category.description}</p>
              <ul
                aria-label={`${category.name} sample topics`}
                className="mt-1 flex flex-wrap gap-2"
              >
                {category.sampleTopics.map((topic) => (
                  <li
                    key={topic}
                    className="rounded-full border border-foreground/10 px-3 py-1 text-xs text-subtle-foreground"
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
