"use client";

import dynamic from "next/dynamic";

import { LoadingSpinner } from "@/components/shared/loading-spinner";

export const LazyTimeline = dynamic(
  () => import("@/features/studio/components/timeline").then((module) => module.Timeline),
  {
    ssr: false,
    loading: () => (
      <div className="grid h-full place-items-center border-t">
        <LoadingSpinner label="Loading the timeline" showLabel />
      </div>
    ),
  },
);

export const LazyPreviewPlayer = dynamic(
  () =>
    import("@/features/studio/components/preview-player").then((module) => module.PreviewPlayer),
  {
    ssr: false,
    loading: () => (
      <div className="grid h-full place-items-center">
        <LoadingSpinner label="Loading the preview" showLabel />
      </div>
    ),
  },
);

export const LazyExportDialog = dynamic(
  () => import("@/features/studio/components/export-dialog").then((module) => module.ExportDialog),
  { ssr: false },
);

export const LazyShortcutsDialog = dynamic(
  () =>
    import("@/features/studio/components/shortcuts-dialog").then(
      (module) => module.ShortcutsDialog,
    ),
  { ssr: false },
);
