"use client";

import { useState } from "react";

import type { CatalogTopic } from "@/features/catalog/types/catalog.types";

interface TopicPagesOptions {
  category: string;
  subcategory: string;
  initialTopics: CatalogTopic[];
  initialCursor: string | null;
}

const loadCatalogApi = () => import("@/features/catalog/api/catalog.api");

export const useTopicPages = ({
  category,
  subcategory,
  initialTopics,
  initialCursor,
}: TopicPagesOptions) => {
  const [topics, setTopics] = useState(initialTopics);
  const [cursor, setCursor] = useState<string | null>(initialCursor);
  const [loading, setLoading] = useState(false);
  const loadMore = async () => {
    if (cursor === null) {
      return;
    }
    setLoading(true);
    try {
      const { loadSubcategoryPage } = await loadCatalogApi();
      const page = await loadSubcategoryPage(category, subcategory, cursor);
      setTopics((current) => [
        ...current,
        ...page.topics.items.filter((topic) => !current.some((item) => item.id === topic.id)),
      ]);
      setCursor(page.topics.nextCursor ?? null);
    } finally {
      setLoading(false);
    }
  };
  return { topics, hasMore: cursor !== null, loading, loadMore };
};
