"use client";

import { createContext, useContext } from "react";

import type { AssetCatalog, TimelineDocument } from "@/features/studio/lib/document";
import type { PublicOp } from "@/features/studio/lib/ops";
import type { QueueStatus } from "@/features/studio/lib/revision-queue";
import type {
  StreamConnection,
  StudioAsset,
  StudioProject,
} from "@/features/studio/types/studio.types";

export interface EditorSession {
  projectId: string;
  project: StudioProject;
  document: TimelineDocument;
  version: number;
  status: QueueStatus;
  assets: readonly StudioAsset[];
  assetConnection: StreamConnection;
  catalog: AssetCatalog;
  edit: (ops: readonly PublicOp[], summary: string) => boolean;
  flush: () => Promise<void>;
  adopt: (project: StudioProject) => void;
  versionNow: () => number;
}

export const EditorSessionContext = createContext<EditorSession | null>(null);

export const useEditorSession = (): EditorSession => {
  const session = useContext(EditorSessionContext);
  if (session === null) {
    throw new Error("useEditorSession is used outside the Studio editor.");
  }
  return session;
};
