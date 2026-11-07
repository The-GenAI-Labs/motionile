"use client";

import dynamic from "next/dynamic";

import { Skeleton } from "@/components/ui/skeleton";

export const LazyVideoTypePicker = dynamic(
  () =>
    import("@/features/generation/components/video-type-picker").then(
      (module) => module.VideoTypePicker,
    ),
  {
    ssr: false,
    loading: () => (
      <Skeleton role="status" aria-label="Loading video types" className="h-40 w-full" />
    ),
  },
);
