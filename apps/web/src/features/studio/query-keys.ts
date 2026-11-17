import type { ExportResolution } from "@/features/studio/types/studio.types";

export const studioKeys = {
  all: ["studio"] as const,
  projects: () => [...studioKeys.all, "projects"] as const,
  projectList: () => [...studioKeys.projects(), "list"] as const,
  project: (projectId: string) => [...studioKeys.projects(), "detail", projectId] as const,
  assets: (projectId: string) => [...studioKeys.all, "assets", projectId] as const,
  revisions: (projectId: string) => [...studioKeys.all, "revisions", projectId] as const,
  exports: (projectId: string) => [...studioKeys.all, "exports", projectId] as const,
  exportList: (projectId: string) => [...studioKeys.exports(projectId), "list"] as const,
  exportDetail: (exportId: string) => [...studioKeys.all, "export", exportId] as const,
  estimate: (projectId: string, resolution: ExportResolution, version: number) =>
    [...studioKeys.exports(projectId), "estimate", resolution, version] as const,
};
