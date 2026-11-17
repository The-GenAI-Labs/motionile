"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  createProject,
  deleteProject,
  getProject,
  listProjects,
  renameProject,
} from "@/features/studio/api/studio.api";
import { studioKeys } from "@/features/studio/query-keys";
import type {
  CreateProjectInput,
  RenameProjectInput,
  StudioProject,
} from "@/features/studio/types/studio.types";
import { useCursorList } from "@/lib/query/use-cursor-list";

export const MEDIA_REFRESH_LEAD_MS = 60_000;
export const MEDIA_MIN_REFRESH_MS = 15_000;

export const mediaRefreshInterval = (
  project: Pick<StudioProject, "mediaExpiresAt"> | undefined,
  now: number,
): number | false => {
  if (project === undefined) {
    return false;
  }
  const untilRefresh = Date.parse(project.mediaExpiresAt) - now - MEDIA_REFRESH_LEAD_MS;
  return Number.isNaN(untilRefresh) ? false : Math.max(untilRefresh, MEDIA_MIN_REFRESH_MS);
};

export const useStudioProjects = () =>
  useCursorList(studioKeys.projectList(), (cursor) => listProjects(cursor));

export const useStudioProject = (projectId: string) =>
  useQuery({
    queryKey: studioKeys.project(projectId),
    queryFn: () => getProject(projectId),
    refetchInterval: (query) => mediaRefreshInterval(query.state.data, Date.now()),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: false,
  });

export const useCreateProject = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: CreateProjectInput) => createProject(input),
    onSuccess: (project) => {
      client.setQueryData(studioKeys.project(project.id), project);
      void client.invalidateQueries({ queryKey: studioKeys.projectList() });
    },
  });
};

export const useRenameProjectFromList = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ projectId, name, baseVersion }: RenameProjectInput) =>
      renameProject(projectId, name, baseVersion),
    onSuccess: (result) => {
      client.setQueryData(studioKeys.project(result.project.id), result.project);
      void client.invalidateQueries({ queryKey: studioKeys.projectList() });
    },
  });
};

export const useDeleteProject = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (projectId: string) => deleteProject(projectId),
    onSuccess: (_, projectId) => {
      client.removeQueries({ queryKey: studioKeys.project(projectId) });
      void client.invalidateQueries({ queryKey: studioKeys.projectList() });
    },
  });
};
