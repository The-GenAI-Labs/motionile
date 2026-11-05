"use client";

import { SearchIcon } from "lucide-react";
import dynamic from "next/dynamic";
import { useDeferredValue, useState } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SearchingStatus } from "@/features/catalog/components/searching-status";
import { CATALOG_SEARCH_MIN_LENGTH } from "@/features/catalog/schemas/catalog.schema";

const ExploreSearchResults = dynamic(
  () =>
    import("@/features/catalog/components/explore-search-results").then(
      (module) => module.ExploreSearchResults,
    ),
  { ssr: false, loading: () => <SearchingStatus /> },
);

export function ExploreSearch() {
  const [query, setQuery] = useState("");
  const deferredQuery = useDeferredValue(query.trim());
  return (
    <section aria-labelledby="topic-search-title" className="space-y-5">
      <div>
        <h2 id="topic-search-title" className="text-2xl font-semibold">
          Find a topic
        </h2>
        <Label htmlFor="topic-search" className="sr-only">
          Search topics
        </Label>
        <div className="relative mt-3 max-w-2xl">
          <SearchIcon
            aria-hidden="true"
            className="absolute top-3 left-3 size-4 text-muted-foreground"
          />
          <Input
            id="topic-search"
            type="search"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
            }}
            placeholder="Search concepts, subjects and skills"
            className="pl-9"
          />
        </div>
      </div>
      {deferredQuery.length >= CATALOG_SEARCH_MIN_LENGTH ? (
        <ExploreSearchResults query={deferredQuery} />
      ) : null}
    </section>
  );
}
