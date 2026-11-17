"use client";

import { Clapperboard } from "lucide-react";
import Link from "next/link";

import { EmptyState } from "@/components/shared/empty-state";
import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { Button } from "@/components/ui/button";
import type { StartIntent } from "@/features/studio/components/create-project-dialog";
import { EditorWorkspace } from "@/features/studio/components/editor-workspace";
import { studioErrorMessage } from "@/features/studio/errors";
import { useStudioProject } from "@/features/studio/hooks/use-studio-projects";
import { useStudioSettings } from "@/features/studio/hooks/use-studio-settings";

interface StudioEditorProps {
  projectId: string;
  startIntent: StartIntent | null;
}

export function StudioEditor({ projectId, startIntent }: StudioEditorProps) {
  const project = useStudioProject(projectId);
  const settings = useStudioSettings();

  if (!settings.enabled) {
    return (
      <div className="px-4 py-8 sm:px-6">
        <h1 className="sr-only">Motionile Studio</h1>
        <EmptyState
          icon={Clapperboard}
          title="Motionile Studio is switched off"
          description="Studio is not accepting edits right now. Your project is kept and comes back when Studio is switched on again."
          action={
            <Button asChild variant="outline">
              <Link href="/studio">Back to Studio projects</Link>
            </Button>
          }
        />
      </div>
    );
  }

  if (project.isPending) {
    return (
      <div className="grid h-[60dvh] place-items-center">
        <h1 className="sr-only">Motionile Studio</h1>
        <LoadingSpinner label="Loading the project" showLabel />
      </div>
    );
  }

  if (project.isError) {
    return (
      <div className="space-y-4 px-4 py-8 sm:px-6">
        <h1 className="text-2xl font-semibold">This project could not be opened</h1>
        <p role="alert">{studioErrorMessage(project.error)}</p>
        <div className="flex gap-2">
          <Button
            variant="outline"
            onClick={() => {
              void project.refetch();
            }}
          >
            Try again
          </Button>
          <Button asChild variant="ghost">
            <Link href="/studio">Back to Studio projects</Link>
          </Button>
        </div>
      </div>
    );
  }

  return <EditorWorkspace project={project.data} startIntent={startIntent} />;
}
