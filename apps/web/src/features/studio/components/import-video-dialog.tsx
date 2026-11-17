"use client";

import { Film } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { CursorPagination } from "@/components/shared/cursor-pagination";
import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { LibraryThumbnail } from "@/features/library/components/library-thumbnail";
import { useLibrary } from "@/features/library/hooks/use-library";
import { studioErrorMessage } from "@/features/studio/errors";
import { useImportJob } from "@/features/studio/hooks/use-studio-assets";
import { formatDuration } from "@/features/studio/lib/timecode";
import { flattenCursorPages } from "@/lib/api/pagination";

interface ImportVideoDialogProps {
  projectId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

function LibraryPicker({ projectId, onImported }: { projectId: string; onImported: () => void }) {
  const library = useLibrary({});
  const importJob = useImportJob(projectId);
  const [failure, setFailure] = useState<string | null>(null);
  const items = flattenCursorPages(library.data?.pages).filter((item) =>
    item.renditions.some((rendition) => rendition.status === "ready"),
  );

  if (library.isPending) {
    return <LoadingSpinner label="Loading your videos" showLabel />;
  }
  if (library.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {studioErrorMessage(library.error)}
      </p>
    );
  }
  if (items.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        You have no finished videos yet.{" "}
        <Link href="/create" className="underline">
          Create a video
        </Link>{" "}
        and import it here once it is ready.
      </p>
    );
  }
  return (
    <div className="space-y-3">
      {failure === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
      <ul
        aria-label="Your finished videos"
        className="grid max-h-[60vh] gap-3 overflow-y-auto sm:grid-cols-2"
      >
        {items.map((item) => (
          <li key={item.jobId} className="flex flex-col gap-2 rounded-lg border bg-surface p-2">
            <div className="relative aspect-video overflow-hidden rounded-md bg-elevated">
              <LibraryThumbnail url={item.thumbnailUrl} />
            </div>
            <p className="line-clamp-2 text-sm font-medium">{item.title}</p>
            <p className="font-mono text-xs text-muted-foreground">
              {item.durationMs === null ? "" : formatDuration(item.durationMs)}
            </p>
            <Button
              size="sm"
              className="mt-auto"
              disabled={importJob.isPending}
              onClick={() => {
                setFailure(null);
                importJob.mutate(item.jobId, {
                  onSuccess: () => {
                    toast.success(
                      `Importing ${item.title}. It appears in the media bin when it is ready.`,
                    );
                    onImported();
                  },
                  onError: (error) => {
                    setFailure(studioErrorMessage(error));
                  },
                });
              }}
            >
              <Film aria-hidden="true" />
              Import <span className="sr-only">{item.title}</span>
            </Button>
          </li>
        ))}
      </ul>
      <CursorPagination
        hasNextPage={library.hasNextPage}
        isFetchingNextPage={library.isFetchingNextPage}
        fetchNextPage={library.fetchNextPage}
        loadMoreLabel="Show more videos"
        endLabel="That is every finished video."
      />
    </div>
  );
}

export function ImportVideoDialog({ projectId, open, onOpenChange }: ImportVideoDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Import a Motionile video</DialogTitle>
          <DialogDescription>
            Pick one of your finished videos. Motionile prepares an editing copy of it in the shape
            of this project.
          </DialogDescription>
        </DialogHeader>
        {open ? (
          <LibraryPicker
            projectId={projectId}
            onImported={() => {
              onOpenChange(false);
            }}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
