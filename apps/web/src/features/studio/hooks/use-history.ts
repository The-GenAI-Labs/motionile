"use client";

import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import {
  listRevisions,
  redoRevision,
  renameProject,
  restoreRevision,
  undoRevision,
} from "@/features/studio/api/studio.api";
import { studioErrorMessage } from "@/features/studio/errors";
import type { EditorSession } from "@/features/studio/hooks/use-editor-session";
import { isVersionConflict } from "@/features/studio/lib/revision-queue";
import { studioKeys } from "@/features/studio/query-keys";
import type { RevisionResult } from "@/features/studio/types/studio.types";
import { ApiError } from "@/lib/api/api-error";
import { getNextPageParam } from "@/lib/api/pagination";

export type HistoryAction =
  | { kind: "undo" }
  | { kind: "redo" }
  | { kind: "restore"; number: number }
  | { kind: "rename"; name: string };

const actionLabels = {
  undo: "Undone",
  redo: "Redone",
  restore: "Version restored",
  rename: "Project renamed",
} as const satisfies Record<HistoryAction["kind"], string>;

const perform = (projectId: string, action: HistoryAction, baseVersion: number) => {
  switch (action.kind) {
    case "undo":
      return undoRevision(projectId, baseVersion);
    case "redo":
      return redoRevision(projectId, baseVersion);
    case "restore":
      return restoreRevision(projectId, baseVersion, action.number);
    case "rename":
      return renameProject(projectId, action.name, baseVersion);
  }
};

export const useRevisions = (projectId: string, enabled: boolean) =>
  useInfiniteQuery({
    queryKey: studioKeys.revisions(projectId),
    queryFn: ({ pageParam }) => listRevisions(projectId, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam,
    enabled,
  });

export const useHistoryActions = (
  session: Pick<EditorSession, "projectId" | "flush" | "adopt" | "versionNow">,
) => {
  const client = useQueryClient();
  const mutation = useMutation({
    mutationFn: async (action: HistoryAction): Promise<RevisionResult> => {
      await session.flush();
      return perform(session.projectId, action, session.versionNow());
    },
    onSuccess: (result, action) => {
      session.adopt(result.project);
      client.setQueryData(studioKeys.project(result.project.id), result.project);
      void client.invalidateQueries({ queryKey: studioKeys.revisions(result.project.id) });
      void client.invalidateQueries({ queryKey: studioKeys.projectList() });
      if (action.kind === "restore" || action.kind === "rename") {
        toast.success(actionLabels[action.kind]);
      }
    },
    onError: (error, action) => {
      const normalized = ApiError.from(error);
      if (isVersionConflict(normalized)) {
        void client.invalidateQueries({ queryKey: studioKeys.project(session.projectId) });
      }
      if (action.kind !== "rename") {
        toast.error(studioErrorMessage(normalized));
      }
    },
  });
  const run = (action: HistoryAction): void => {
    mutation.mutate(action);
  };
  const rename = async (name: string): Promise<void> => {
    await mutation.mutateAsync({ kind: "rename", name });
  };
  return { run, rename, pending: mutation.isPending };
};
