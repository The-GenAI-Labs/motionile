"use client";

import { useEffect } from "react";
import { toast } from "sonner";

import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { useCurrentUser } from "@/features/auth/hooks/use-current-user";
import { ChatPanel } from "@/features/studio/components/chat-panel";
import { Inspector } from "@/features/studio/components/inspector";
import {
  LazyExportDialog,
  LazyPreviewPlayer,
  LazyShortcutsDialog,
  LazyTimeline,
} from "@/features/studio/components/lazy-editor-parts";
import { MediaBin } from "@/features/studio/components/media-bin";
import { PanelSplitter } from "@/features/studio/components/panel-splitter";
import { TopBar } from "@/features/studio/components/top-bar";
import { useAgentChat } from "@/features/studio/hooks/use-agent-chat";
import {
  type EditorSession,
  EditorSessionContext,
} from "@/features/studio/hooks/use-editor-session";
import { useEditorShortcuts } from "@/features/studio/hooks/use-editor-shortcuts";
import { useHistoryActions } from "@/features/studio/hooks/use-history";
import { useMediaQuery, WIDE_EDITOR_QUERY } from "@/features/studio/hooks/use-media-query";
import { useRevisionQueue } from "@/features/studio/hooks/use-revision-queue";
import { assetCatalogOf, useStudioAssets } from "@/features/studio/hooks/use-studio-assets";
import { useStudioSettings } from "@/features/studio/hooks/use-studio-settings";
import { documentDurationMs } from "@/features/studio/lib/document";
import { addTextEdit, deleteEdit, type Edit, splitEdit } from "@/features/studio/lib/edits";
import { readStoredLayout, writeStoredLayout } from "@/features/studio/lib/layout-storage";
import { nextShuttle } from "@/features/studio/lib/shortcuts";
import { frameStep, neighbourOf, zoomedBy } from "@/features/studio/lib/timeline-math";
import { useStudioEditorStore } from "@/features/studio/store/studio-editor.store";
import type { StudioProject } from "@/features/studio/types/studio.types";

const CHAT_PANEL_ID = "studio-assistant-panel";

interface EditorWorkspaceProps {
  project: StudioProject;
  startIntent: "import" | "upload" | null;
}

export function EditorWorkspace({ project, startIntent }: EditorWorkspaceProps) {
  const { assets, connection } = useStudioAssets(project.id, project.assets);
  const catalog = assetCatalogOf(assets);
  const queue = useRevisionQueue(project, catalog);
  const settings = useStudioSettings();
  const user = useCurrentUser();
  const wide = useMediaQuery(WIDE_EDITOR_QUERY, true);
  const chatPercent = useStudioEditorStore((state) => state.chatPercent);
  const chatOpen = useStudioEditorStore((state) => state.chatOpen);
  const shortcutsOpen = useStudioEditorStore((state) => state.shortcutsOpen);
  const exportOpen = useStudioEditorStore((state) => state.exportOpen);
  const store = useStudioEditorStore.getState();

  const session: EditorSession = {
    projectId: project.id,
    project: queue.project,
    document: queue.document,
    version: queue.version,
    status: queue.status,
    assets,
    assetConnection: connection,
    catalog,
    edit: queue.edit,
    flush: queue.flush,
    adopt: queue.adopt,
    versionNow: queue.versionNow,
  };
  const history = useHistoryActions(session);
  const chat = useAgentChat(session);
  const userId = user.data?.id ?? null;
  const durationMs = documentDurationMs(queue.document);

  useEffect(() => {
    useStudioEditorStore.getState().reset();
  }, [project.id]);

  useEffect(() => {
    if (userId === null) {
      return;
    }
    const stored = readStoredLayout(userId);
    if (stored !== null) {
      useStudioEditorStore.getState().setChatPercent(stored.chatPercent);
    }
  }, [userId]);

  useEffect(() => {
    const existing = new Set(
      queue.document.tracks.flatMap((track) => [track.id, ...track.clips.map((clip) => clip.id)]),
    );
    useStudioEditorStore.getState().dropFromSelection(existing);
  }, [queue.document]);

  const commitChatPercent = (percent: number) => {
    store.setChatPercent(percent);
    if (userId !== null) {
      writeStoredLayout(userId, { chatPercent: useStudioEditorStore.getState().chatPercent });
    }
  };

  const apply = (edit: Edit | null) => {
    if (edit !== null) {
      queue.edit(edit.ops, edit.summary);
    }
  };

  const playheadNow = () => useStudioEditorStore.getState().playheadMs;
  const seek = (ms: number) => {
    store.setPlayhead(Math.min(Math.max(0, ms), durationMs));
  };

  useEditorShortcuts({
    "toggle-play": () => {
      if (durationMs === 0) {
        return;
      }
      const state = useStudioEditorStore.getState();
      if (!state.playing && state.playheadMs >= durationMs) {
        state.setPlayhead(0);
      }
      state.setPlaying(!state.playing);
    },
    "shuttle-back": () => {
      store.setShuttle(nextShuttle(useStudioEditorStore.getState().shuttle, -1));
    },
    "shuttle-stop": () => {
      store.setPlaying(false);
    },
    "shuttle-forward": () => {
      store.setShuttle(nextShuttle(useStudioEditorStore.getState().shuttle, 1));
    },
    "frame-back": () => {
      seek(frameStep(playheadNow(), queue.document.fps, -1));
    },
    "frame-forward": () => {
      seek(frameStep(playheadNow(), queue.document.fps, 1));
    },
    "second-back": () => {
      seek(playheadNow() - 1_000);
    },
    "second-forward": () => {
      seek(playheadNow() + 1_000);
    },
    "go-start": () => {
      seek(0);
    },
    "go-end": () => {
      seek(durationMs);
    },
    split: () => {
      const edit = splitEdit(
        queue.document,
        useStudioEditorStore.getState().selection.clipIds,
        playheadNow(),
      );
      if (edit === null) {
        toast.info("Move the playhead over a clip to split it.");
        return;
      }
      apply(edit);
    },
    delete: () => {
      apply(deleteEdit(useStudioEditorStore.getState().selection.clipIds, false));
    },
    "ripple-delete": () => {
      apply(deleteEdit(useStudioEditorStore.getState().selection.clipIds, true));
    },
    undo: () => {
      history.run({ kind: "undo" });
    },
    redo: () => {
      history.run({ kind: "redo" });
    },
    "toggle-snap": () => {
      store.toggleSnapping();
      toast.info(useStudioEditorStore.getState().snapping ? "Snapping on" : "Snapping off");
    },
    "zoom-in": () => {
      store.setZoom(zoomedBy(useStudioEditorStore.getState().pxPerSecond, 1));
    },
    "zoom-out": () => {
      store.setZoom(zoomedBy(useStudioEditorStore.getState().pxPerSecond, -1));
    },
    "previous-clip": () => {
      const current = useStudioEditorStore.getState().selection.clipIds.at(-1);
      const target =
        current === undefined
          ? queue.document.tracks.flatMap((track) => track.clips).at(0)
          : neighbourOf(queue.document, current, -1);
      if (target !== undefined) {
        store.selectClip(target.id, false);
        store.setPlayhead(target.startMs);
      }
    },
    "next-clip": () => {
      const current = useStudioEditorStore.getState().selection.clipIds.at(-1);
      const target =
        current === undefined
          ? queue.document.tracks.flatMap((track) => track.clips).at(0)
          : neighbourOf(queue.document, current, 1);
      if (target !== undefined) {
        store.selectClip(target.id, false);
        store.setPlayhead(target.startMs);
      }
    },
    "clear-selection": () => {
      store.clearSelection();
    },
    "add-title": () => {
      apply(addTextEdit(queue.document, playheadNow()));
    },
    help: () => {
      store.setShortcutsOpen(true);
    },
  });

  const chatPanel = (
    <ChatPanel
      messages={chat.messages}
      running={chat.running}
      agentEnabled={settings.agentEnabled}
      turnCredits={settings.agentTurnCredits}
      currentVersion={queue.version}
      undoPending={history.pending}
      onSend={chat.send}
      onUndo={() => {
        history.run({ kind: "undo" });
      }}
    />
  );

  return (
    <EditorSessionContext value={session}>
      <div data-workspace="full" className="flex h-dvh flex-col overflow-hidden bg-background">
        <div className="flex min-h-0 flex-1">
          {wide ? (
            <>
              <aside
                id={CHAT_PANEL_ID}
                aria-label="Assistant"
                className="min-w-0 shrink-0 border-r"
                style={{ width: `${chatPercent.toString()}%` }}
              >
                {chatPanel}
              </aside>
              <PanelSplitter
                percent={chatPercent}
                controls={CHAT_PANEL_ID}
                onChange={store.setChatPercent}
                onCommit={commitChatPercent}
              />
            </>
          ) : null}
          <div className="flex min-w-0 flex-1 flex-col">
            <TopBar
              project={queue.project}
              name={queue.document.name}
              aspect={queue.document.aspect}
              status={queue.status}
              version={queue.version}
              historyPending={history.pending}
              showAssistantToggle={!wide}
              onToggleAssistant={() => {
                store.setChatOpen(true);
              }}
              onUndo={() => {
                history.run({ kind: "undo" });
              }}
              onRedo={() => {
                history.run({ kind: "redo" });
              }}
              onRestore={(number) => {
                history.run({ kind: "restore", number });
              }}
              onRename={(name) => {
                history.run({ kind: "rename", name });
              }}
              onShortcuts={() => {
                store.setShortcutsOpen(true);
              }}
              onExport={() => {
                store.setExportOpen(true);
              }}
            />
            <div className="grid min-h-0 flex-[3] grid-cols-[minmax(11rem,16rem)_minmax(0,1fr)_minmax(13rem,19rem)]">
              <MediaBin startIntent={startIntent} />
              <LazyPreviewPlayer />
              <Inspector />
            </div>
            <div className="min-h-[12rem] flex-[2]">
              <LazyTimeline />
            </div>
          </div>
        </div>
        {wide ? null : (
          <Sheet open={chatOpen} onOpenChange={store.setChatOpen}>
            <SheetContent side="left" className="w-full max-w-md gap-0 p-0 sm:max-w-md">
              <SheetTitle className="sr-only">Assistant</SheetTitle>
              <SheetDescription className="sr-only">
                Ask the assistant to edit the timeline.
              </SheetDescription>
              {chatPanel}
            </SheetContent>
          </Sheet>
        )}
        {shortcutsOpen ? (
          <LazyShortcutsDialog open={shortcutsOpen} onOpenChange={store.setShortcutsOpen} />
        ) : null}
        {exportOpen ? (
          <LazyExportDialog open={exportOpen} onOpenChange={store.setExportOpen} />
        ) : null}
      </div>
    </EditorSessionContext>
  );
}
