"use client";

import { CursorPagination } from "@/components/shared/cursor-pagination";
import { TopicCard } from "@/features/catalog/components/topic-card";
import { useTopicPages } from "@/features/catalog/hooks/use-topic-pages";
import type { CatalogTopic } from "@/features/catalog/types/catalog.types";

interface TopicListProps {
  category: string;
  subcategory: string;
  initialTopics: CatalogTopic[];
  initialCursor: string | null;
}

export function TopicList({ category, subcategory, initialTopics, initialCursor }: TopicListProps) {
  const { topics, hasMore, loading, loadMore } = useTopicPages({
    category,
    subcategory,
    initialTopics,
    initialCursor,
  });
  return (
    <div>
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {topics.map((topic) => (
          <TopicCard
            key={topic.id}
            topic={topic}
            href={`/explore/${category}/${subcategory}/${topic.slug}`}
          />
        ))}
      </div>
      <CursorPagination
        hasNextPage={hasMore}
        isFetchingNextPage={loading}
        fetchNextPage={loadMore}
        endLabel="All topics are shown."
      />
    </div>
  );
}
