import { BrandMarkIcon } from "@/components/shared/brand-mark-icon";
import { showcaseCategories } from "@/config/showcase";
import { ChapterHeading, Mark } from "@/features/marketing/components/chapter-heading";

export function TopicShowcase() {
  return (
    <section id="topics" aria-labelledby="categories-title" className="chapter-7 py-20 sm:py-28">
      <div className="mx-auto w-full max-w-7xl px-4 sm:px-6">
        <ChapterHeading
          id="categories-title"
          label="Explain anything"
          title={
            <>
              Start from a catalog, or <Mark>ask anything</Mark>
            </>
          }
          description="Curated categories and topics to get going, and room for any question you can type."
        />
        <ul
          aria-label="Categories"
          className="mt-14 grid gap-x-5 gap-y-8 sm:mt-20 sm:grid-cols-2 lg:grid-cols-3"
        >
          {showcaseCategories.map((category) => (
            <li key={category.slug} className="group flex flex-col">
              <h3 className="self-start rounded-t-xl font-semibold border border-b-0 border-foreground/15 bg-surface px-4 py-2 text-sm transition-colors duration-200 group-hover:border-brand group-hover:bg-brand group-hover:text-brand-foreground">
                {category.name}
              </h3>
              <div className="flex flex-1 flex-col gap-5 rounded-xl rounded-tl-none border border-foreground/15 bg-surface p-5 transition-colors duration-200 group-hover:border-brand">
                <p className="text-subtle-foreground">{category.description}</p>
                <ul
                  aria-label={`${category.name} sample topics`}
                  className="mt-auto flex flex-col gap-1.5"
                >
                  {category.sampleTopics.map((topic) => (
                    <li
                      key={topic}
                      className="flex items-center gap-2.5 rounded-lg bg-background px-3 py-2 text-sm"
                    >
                      <BrandMarkIcon className="size-3 shrink-0" />
                      {topic}
                    </li>
                  ))}
                </ul>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
