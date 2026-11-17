"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, useSyncExternalStore } from "react";
import { toast } from "sonner";

import { createRevision, getProject } from "@/features/studio/api/studio.api";
import { operationErrorMessage, studioErrorMessages } from "@/features/studio/errors";
import type { AssetCatalog } from "@/features/studio/lib/document";
import type { PublicOp } from "@/features/studio/lib/ops";
import { type QueueNotice, RevisionQueue } from "@/features/studio/lib/revision-queue";
import { studioKeys } from "@/features/studio/query-keys";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";
import type { StudioProject } from "@/features/studio/types/studio.types";

const refusalMessage = (code: string): string =>
  studioErrorMessages[code] ?? operationErrorMessage(code);

export const noticeMessage = (notice: QueueNotice): string => {
  switch (notice.kind) {
    case "rejected":
      return notice.local
        ? refusalMessage(notice.code)
        : `${refusalMessage(notice.code)} The change was undone.`;
    case "replayed":
      return "The project changed elsewhere. Your edits were applied on top of the latest version.";
    case "discarded":
      return "The project changed elsewhere and your latest edits no longer fit, so they were discarded.";
    case "offline":
      return notice.willRetry
        ? "Your edits could not be saved yet. Motionile will try again in a moment."
        : "Your edits could not be saved and were discarded. Check your connection.";
  }
};

const showNotice = (notice: QueueNotice): void => {
  const message = noticeMessage(notice);
  if (notice.kind === "replayed") {
    toast.info(message);
    return;
  }
  toast.error(message);
};

export const useRevisionQueue = (project: StudioProject, catalog: AssetCatalog) => {
  const client = useQueryClient();
  const remapSelection = useStudioEditorStore((state) => state.remapSelection);
  const [queue] = useState(
    () =>
      new RevisionQueue(
        project,
        {
          send: (baseVersion, ops, summary) =>
            createRevision(project.id, baseVersion, ops, summary),
          reload: () => getProject(project.id),
        },
        {
          assets: catalog,
          onNotice: showNotice,
          onConfirmed: (confirmed) => {
            client.setQueryData(studioKeys.project(confirmed.id), confirmed);
            void client.invalidateQueries({ queryKey: studioKeys.revisions(confirmed.id) });
          },
          onIdsAssigned: remapSelection,
        },
      ),
  );
  const snapshot = useSyncExternalStore(queue.subscribe, queue.getSnapshot, queue.getSnapshot);

  useEffect(() => {
    queue.setAssets(catalog);
  }, [queue, catalog]);

  useEffect(() => {
    queue.adopt(project);
  }, [queue, project]);

  useEffect(
    () => () => {
      void queue.flush();
    },
    [queue],
  );

  useEffect(() => {
    if (snapshot.status === "idle") {
      return undefined;
    }
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
    };
  }, [snapshot.status]);

  const edit = (ops: readonly PublicOp[], summary: string): boolean => queue.edit(ops, summary);
  const flush = (): Promise<void> => queue.flush();
  const adopt = (next: StudioProject): void => {
    queue.adopt(next);
  };
  const versionNow = (): number => queue.getSnapshot().version;

  return { ...snapshot, edit, flush, adopt, versionNow };
};
