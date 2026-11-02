"use client";

import dynamic from "next/dynamic";

import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { Skeleton } from "@/components/ui/skeleton";

const editorLoading = () => (
  <div className="space-y-3">
    <Skeleton className="h-88 w-full" />
    <LoadingSpinner label="Loading the editor" />
  </div>
);

export const LazyMarkdownEditor = dynamic(
  () => import("@/features/skills/components/markdown-editor"),
  { ssr: false, loading: editorLoading },
);
