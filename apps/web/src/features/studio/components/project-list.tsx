"use client";

import { Clapperboard, Film, Pencil, Plus, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { CursorPagination } from "@/components/shared/cursor-pagination";
import { EmptyState } from "@/components/shared/empty-state";
import { LoadingSpinner } from "@/components/shared/loading-spinner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  CreateProjectDialog,
  type StartIntent,
} from "@/features/studio/components/create-project-dialog";
import { RenameProjectDialog } from "@/features/studio/components/rename-project-dialog";
import { studioErrorMessage } from "@/features/studio/errors";
import { useDeleteProject, useStudioProjects } from "@/features/studio/hooks/use-studio-projects";
import { useStudioSettings } from "@/features/studio/hooks/use-studio-settings";
import { formatDuration } from "@/features/studio/lib/timecode";
import { aspectLabels } from "@/features/studio/schemas/studio.schema";
import type { StudioProjectSummary } from "@/features/studio/types/studio.types";
import { flattenCursorPages } from "@/lib/api/pagination";
import { formatDateTime } from "@/lib/utils/format";

function ProjectCard({ project }: { project: StudioProjectSummary }) {
  const remove = useDeleteProject();
  const [renaming, setRenaming] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  return (
    <li>
      <article
        aria-labelledby={`project-${project.id}`}
        className="flex h-full flex-col gap-4 rounded-lg border bg-surface p-4"
      >
        <div className="flex items-start gap-3">
          <span className="grid size-10 shrink-0 place-items-center rounded-md bg-elevated text-subtle-foreground">
            <Film aria-hidden="true" className="size-5" />
          </span>
          <div className="min-w-0 flex-1">
            <h2 id={`project-${project.id}`} className="truncate text-base font-medium">
              <Link
                href={`/studio/${project.id}`}
                className="rounded-sm outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-ring"
              >
                {project.name}
              </Link>
            </h2>
            <p className="text-sm text-muted-foreground">
              Edited {formatDateTime(project.updatedAt)}
            </p>
          </div>
        </div>
        <dl className="flex flex-wrap gap-2 text-sm">
          <div className="flex items-center gap-1">
            <dt className="sr-only">Shape</dt>
            <dd>
              <Badge variant="outline">{aspectLabels[project.aspect]}</Badge>
            </dd>
          </div>
          <div className="flex items-center gap-1">
            <dt className="sr-only">Length</dt>
            <dd className="font-mono text-subtle-foreground">
              {formatDuration(project.durationMs)}
            </dd>
          </div>
          <div className="flex items-center gap-1">
            <dt className="sr-only">Frame rate</dt>
            <dd className="font-mono text-subtle-foreground">{`${project.fps.toString()} fps`}</dd>
          </div>
        </dl>
        <div className="mt-auto flex gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setRenaming(true);
            }}
          >
            <Pencil aria-hidden="true" />
            Rename <span className="sr-only">{project.name}</span>
          </Button>
          <ConfirmDialog
            title="Delete this project?"
            description={`"${project.name}" and its media, versions and exports are deleted. This cannot be undone.`}
            confirmLabel="Delete project"
            destructive
            error={failure}
            onOpenChange={() => {
              setFailure(null);
            }}
            onConfirm={async () => {
              try {
                await remove.mutateAsync(project.id);
                toast.success("Project deleted.");
              } catch (error) {
                setFailure(studioErrorMessage(error));
                throw error;
              }
            }}
            trigger={
              <Button variant="outline" size="sm">
                <Trash2 aria-hidden="true" />
                Delete <span className="sr-only">{project.name}</span>
              </Button>
            }
          />
        </div>
      </article>
      {renaming ? (
        <RenameProjectDialog project={project} open={renaming} onOpenChange={setRenaming} />
      ) : null}
    </li>
  );
}

export function ProjectList() {
  const projects = useStudioProjects();
  const settings = useStudioSettings();
  const [creating, setCreating] = useState(false);
  const [intent, setIntent] = useState<StartIntent | null>(null);
  const items = flattenCursorPages(projects.data?.pages);

  const start = (next: StartIntent | null) => {
    setIntent(next);
    setCreating(true);
  };

  const dialog = <CreateProjectDialog open={creating} onOpenChange={setCreating} intent={intent} />;

  if (!settings.enabled) {
    return (
      <EmptyState
        icon={Clapperboard}
        title="Motionile Studio is switched off"
        description="Studio is not accepting new projects or edits right now. Your projects are kept and come back when it is switched on again."
      />
    );
  }

  if (projects.isPending) {
    return <LoadingSpinner label="Loading your Studio projects" />;
  }

  if (projects.isError) {
    return (
      <div role="alert" className="space-y-3 rounded-lg border p-6">
        <p>{studioErrorMessage(projects.error)}</p>
        <Button
          variant="outline"
          onClick={() => {
            void projects.refetch();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <>
        <EmptyState
          icon={Clapperboard}
          title="No Studio projects yet"
          description="Start from one of your finished Motionile videos or from your own footage. You edit on a timeline and the assistant can make changes for you."
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button
                onClick={() => {
                  start("import");
                }}
              >
                <Film aria-hidden="true" />
                Import a Motionile video
              </Button>
              <Button
                variant="outline"
                onClick={() => {
                  start("upload");
                }}
              >
                <Upload aria-hidden="true" />
                Upload footage
              </Button>
            </div>
          }
        />
        {dialog}
      </>
    );
  }

  return (
    <section aria-labelledby="studio-projects-heading" className="space-y-4">
      <div className="flex items-center justify-between gap-4">
        <h2 id="studio-projects-heading" className="text-lg font-medium">
          Your projects
        </h2>
        <Button
          onClick={() => {
            start(null);
          }}
        >
          <Plus aria-hidden="true" />
          New project
        </Button>
      </div>
      <ul aria-label="Studio projects" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {items.map((project) => (
          <ProjectCard key={project.id} project={project} />
        ))}
      </ul>
      <CursorPagination
        hasNextPage={projects.hasNextPage}
        isFetchingNextPage={projects.isFetchingNextPage}
        fetchNextPage={projects.fetchNextPage}
        loadMoreLabel="Show more projects"
        endLabel="That is every project."
      />
      {dialog}
    </section>
  );
}
