"use client";

import dynamic from "next/dynamic";

import { LoadingSpinner } from "@/components/shared/loading-spinner";

export const LazyMarkdownPreview = dynamic(
  () => import("@/features/skills/components/markdown-preview"),
  {
    ssr: false,
    loading: () => <LoadingSpinner label="Loading the preview" />,
  },
);
