"use client";

import dynamic from "next/dynamic";

import { Skeleton } from "@/components/ui/skeleton";

export const LazyFormatFields = dynamic(
  () =>
    import("@/features/generation/components/format-fields").then((module) => module.FormatFields),
  {
    ssr: false,
    loading: () => (
      <Skeleton role="status" aria-label="Loading the video type details" className="h-32 w-full" />
    ),
  },
);
