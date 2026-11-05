"use client";

import { SearchingStatus } from "@/features/catalog/components/searching-status";
import { TopicCard } from "@/features/catalog/components/topic-card";
import { useCatalogSearch } from "@/features/catalog/hooks/use-catalog-search";
import { QueryProvider } from "@/lib/query/query-provider";

interface ExploreSearchResultsProps {
  query: string;
}

function SearchResults({ query }: ExploreSearchResultsProps) {
  const results = useCatalogSearch(query);
  return (
    <>
      {results.isFetching ? <SearchingStatus /> : null}
      {results.isError ? (
        <p role="alert" className="text-sm text-destructive">
          Search is unavailable right now.
        </p>
      ) : null}
      {results.data ? (
        results.data.items.length > 0 ? (
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {results.data.items.map((topic) => (
              <TopicCard key={topic.id} topic={topic} href={topic.path} />
            ))}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">No topics matched “{query}”.</p>
        )
      ) : null}
    </>
  );
}

export function ExploreSearchResults({ query }: ExploreSearchResultsProps) {
  return (
    <QueryProvider>
      <SearchResults query={query} />
    </QueryProvider>
  );
}
