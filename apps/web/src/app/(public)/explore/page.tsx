import { ArrowUpRightIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button-variants";
import { publicAuthLinks } from "@/config/navigation";
import { showcaseCategories } from "@/config/showcase";
import { catalogTree } from "@/features/catalog/api/catalog.server.api";
import { CatalogBreadcrumbs } from "@/features/catalog/components/breadcrumbs";
import { ExploreSearch } from "@/features/catalog/components/explore-search";
import { ExploreGallery } from "@/features/marketing/components/explore-gallery";
import { Accent, Eyebrow, SectionHeading } from "@/features/marketing/components/section-heading";
import { buildMetadata } from "@/lib/seo/metadata";

export const revalidate = 3600;
export const dynamic = "force-dynamic";
export const metadata = buildMetadata({
  title: "Explore",
  description:
    "Explore the Motionile gallery of animated explainer videos and browse topics across education, technology and more.",
  path: "/explore",
});

interface SubjectCard {
  key: string;
  name: string;
  description: string | null;
  detail: string;
  href: `/explore/${string}` | null;
}

const loadSubjects = async (): Promise<SubjectCard[] | null> => {
  try {
    const tree = await catalogTree();
    return tree.categories.map((category) => ({
      key: category.id,
      name: category.name,
      description: category.description,
      detail: `${String(category.children.length)} subcategories`,
      href: `/explore/${category.slug}`,
    }));
  } catch {
    return null;
  }
};

const cardClassName =
  "group flex h-full flex-col gap-3 rounded-2xl border border-foreground/10 bg-surface/40 p-6 transition-colors hover:border-brand/50 hover:bg-surface";

export default async function ExplorePage() {
  const subjects = await loadSubjects();
  const catalogAvailable = subjects !== null;
  const cards: SubjectCard[] =
    subjects ??
    showcaseCategories.map((category) => ({
      key: category.slug,
      name: category.name,
      description: category.description,
      detail: category.sampleTopics.join(" · "),
      href: null,
    }));
  return (
    <div className="-mt-16 pt-16 pb-24">
      <div className="mx-auto w-full max-w-7xl px-4 pt-6 sm:px-6">
        <CatalogBreadcrumbs items={[{ name: "Explore", path: "/explore" }]} />
      </div>
      <header className="relative mx-auto flex w-full max-w-4xl flex-col items-center px-4 pt-14 pb-16 text-center sm:px-6 sm:pt-20">
        <div
          aria-hidden="true"
          className="glow-pulse absolute top-0 left-1/2 -z-0 h-72 w-[40rem] max-w-[120vw] -translate-x-1/2 rounded-full bg-brand/20 blur-[120px]"
        />
        <div className="relative flex flex-col items-center">
          <Eyebrow>Our gallery ↗</Eyebrow>
          <h1 className="mt-6 text-4xl leading-[1.05] font-semibold tracking-tighter text-balance sm:text-6xl">
            Explore the gallery and <Accent>see ideas come alive</Accent>
          </h1>
          <p className="mt-5 max-w-2xl text-base text-pretty text-subtle-foreground sm:text-lg">
            From a single question to a narrated, animated explainer. Hover a preview to play it,
            then make one of your own.
          </p>
          <Link
            href={publicAuthLinks.getStarted.href}
            prefetch={false}
            className={buttonVariants({ variant: "brand", size: "pill", className: "mt-8" })}
          >
            Start creating
          </Link>
        </div>
      </header>
      <ExploreGallery />
      <section
        aria-labelledby="categories-title"
        className="mx-auto w-full max-w-7xl px-4 pt-24 sm:px-6"
      >
        <SectionHeading
          id="categories-title"
          eyebrow="Browse by subject"
          title="Pick a subject, then a topic"
          description="Choose a subject and turn a focused topic into a clear animated explainer."
        />
        <ul aria-label="Categories" className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {cards.map((card, index) => {
            const body = (
              <>
                <span className="flex items-center justify-between font-mono text-xs text-muted-foreground">
                  {String(index + 1).padStart(2, "0")}
                  {card.href ? (
                    <ArrowUpRightIcon
                      aria-hidden="true"
                      className="size-4 transition-colors group-hover:text-brand"
                    />
                  ) : null}
                </span>
                <h3 className="text-xl font-semibold tracking-tight">{card.name}</h3>
                {card.description ? (
                  <p className="text-sm text-subtle-foreground">{card.description}</p>
                ) : null}
                <p className="mt-auto pt-2 font-mono text-xs text-muted-foreground">
                  {card.detail}
                </p>
              </>
            );
            return (
              <li key={card.key} className="scroll-reveal">
                {card.href ? (
                  <Link
                    href={card.href}
                    className={`${cardClassName} focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:outline-none`}
                  >
                    {body}
                  </Link>
                ) : (
                  <div className={cardClassName}>{body}</div>
                )}
              </li>
            );
          })}
        </ul>
        {catalogAvailable ? null : (
          <p className="mt-6 text-sm text-muted-foreground">
            The full topic catalog is loading again shortly. These are the subjects it covers.
          </p>
        )}
      </section>
      {catalogAvailable ? (
        <div className="mx-auto w-full max-w-7xl px-4 pt-16 sm:px-6">
          <ExploreSearch />
        </div>
      ) : null}
    </div>
  );
}
