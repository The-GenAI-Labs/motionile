"use client";

import { ArrowLeft, Bot, Download, Keyboard, Redo2, Undo2 } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ProjectTitle } from "@/features/studio/components/project-title";
import { VersionHistory } from "@/features/studio/components/version-history";
import type { AspectName } from "@/features/studio/lib/document";
import type { QueueStatus } from "@/features/studio/lib/revision-queue";
import { aspectLabels } from "@/features/studio/schemas/studio.schema";
import type { StudioProject } from "@/features/studio/types/studio.types";

const statusLabels = {
  idle: "All changes saved",
  pending: "Unsaved changes",
  saving: "Saving",
} as const satisfies Record<QueueStatus, string>;

interface TopBarProps {
  project: StudioProject;
  name: string;
  aspect: AspectName;
  status: QueueStatus;
  version: number;
  historyPending: boolean;
  showAssistantToggle: boolean;
  onToggleAssistant: () => void;
  onUndo: () => void;
  onRedo: () => void;
  onRestore: (number: number) => void;
  onRename: (name: string) => Promise<void>;
  onShortcuts: () => void;
  onExport: () => void;
}

export function TopBar({
  project,
  name,
  aspect,
  status,
  version,
  historyPending,
  showAssistantToggle,
  onToggleAssistant,
  onUndo,
  onRedo,
  onRestore,
  onRename,
  onShortcuts,
  onExport,
}: TopBarProps) {
  const canUndo = project.canUndo || status !== "idle";
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b bg-surface px-2">
      <Button asChild variant="ghost" size="icon-sm">
        <Link href="/studio">
          <ArrowLeft aria-hidden="true" />
          <span className="sr-only">Back to Studio projects</span>
        </Link>
      </Button>
      {showAssistantToggle ? (
        <Button variant="ghost" size="sm" onClick={onToggleAssistant}>
          <Bot aria-hidden="true" />
          Assistant
        </Button>
      ) : null}
      <ProjectTitle name={name} disabled={historyPending} onRename={onRename} />
      <Badge variant="outline" className="font-mono">
        <span className="sr-only">{`${aspectLabels[aspect]}, `}</span>
        <span aria-hidden="true">{aspect}</span>
      </Badge>
      <p role="status" className="hidden text-xs text-muted-foreground md:block">
        {statusLabels[status]}
      </p>
      <div className="ml-auto flex items-center gap-1">
        <Button
          variant="ghost"
          size="icon-sm"
          disabled={!canUndo || historyPending}
          onClick={onUndo}
          aria-keyshortcuts="Control+Z Meta+Z"
        >
          <Undo2 aria-hidden="true" />
          <span className="sr-only">Undo</span>
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          disabled={!project.canRedo || historyPending || status !== "idle"}
          onClick={onRedo}
          aria-keyshortcuts="Shift+Control+Z Shift+Meta+Z"
        >
          <Redo2 aria-hidden="true" />
          <span className="sr-only">Redo</span>
        </Button>
        <VersionHistory
          projectId={project.id}
          currentVersion={version}
          disabled={historyPending}
          onRestore={onRestore}
        />
        <Button variant="ghost" size="icon-sm" onClick={onShortcuts} aria-keyshortcuts="?">
          <Keyboard aria-hidden="true" />
          <span className="sr-only">Keyboard shortcuts</span>
        </Button>
        <Button size="sm" onClick={onExport}>
          <Download aria-hidden="true" />
          Export
        </Button>
      </div>
    </header>
  );
}
