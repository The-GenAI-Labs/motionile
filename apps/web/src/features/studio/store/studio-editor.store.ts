import { create } from "zustand";

import { clamp, clampZoom, DEFAULT_PX_PER_SECOND } from "@/features/studio/lib/timeline-math";

export const CHAT_MIN_PERCENT = 20;
export const CHAT_MAX_PERCENT = 40;
export const CHAT_DEFAULT_PERCENT = 25;
export const SHUTTLE_RATES = [1, 2, 4] as const;

export type DragKind = "move" | "trim-start" | "trim-end";

export interface DragState {
  kind: DragKind;
  clipId: string;
  previewStartMs: number;
  previewEndMs: number;
  previewTrackId: string;
}

export interface Selection {
  clipIds: readonly string[];
  trackId: string | null;
}

interface StudioEditorState {
  selection: Selection;
  playheadMs: number;
  playing: boolean;
  shuttle: number;
  pxPerSecond: number;
  snapping: boolean;
  chatPercent: number;
  chatOpen: boolean;
  shortcutsOpen: boolean;
  exportOpen: boolean;
  drag: DragState | null;
  selectClip: (clipId: string, extend: boolean) => void;
  selectTrack: (trackId: string | null) => void;
  clearSelection: () => void;
  remapSelection: (mapping: ReadonlyMap<string, string>) => void;
  dropFromSelection: (existing: ReadonlySet<string>) => void;
  setPlayhead: (ms: number) => void;
  setPlaying: (playing: boolean) => void;
  setShuttle: (rate: number) => void;
  setZoom: (pxPerSecond: number) => void;
  toggleSnapping: () => void;
  setChatPercent: (percent: number) => void;
  setChatOpen: (open: boolean) => void;
  setShortcutsOpen: (open: boolean) => void;
  setExportOpen: (open: boolean) => void;
  setDrag: (drag: DragState | null) => void;
  reset: () => void;
}

const initialState = {
  selection: { clipIds: [], trackId: null } satisfies Selection,
  playheadMs: 0,
  playing: false,
  shuttle: 0,
  pxPerSecond: DEFAULT_PX_PER_SECOND,
  snapping: true,
  chatPercent: CHAT_DEFAULT_PERCENT,
  chatOpen: false,
  shortcutsOpen: false,
  exportOpen: false,
  drag: null,
};

export const clampChatPercent = (percent: number): number =>
  clamp(Math.round(percent), CHAT_MIN_PERCENT, CHAT_MAX_PERCENT);

export const useStudioEditorStore = create<StudioEditorState>()((set) => ({
  ...initialState,
  selectClip: (clipId, extend) => {
    set((current) => {
      if (!extend) {
        return { selection: { clipIds: [clipId], trackId: null } };
      }
      const already = current.selection.clipIds.includes(clipId);
      return {
        selection: {
          clipIds: already
            ? current.selection.clipIds.filter((id) => id !== clipId)
            : [...current.selection.clipIds, clipId],
          trackId: null,
        },
      };
    });
  },
  selectTrack: (trackId) => {
    set({ selection: { clipIds: [], trackId } });
  },
  clearSelection: () => {
    set({ selection: { clipIds: [], trackId: null } });
  },
  remapSelection: (mapping) => {
    set((current) => ({
      selection: {
        clipIds: current.selection.clipIds.map((id) => mapping.get(id) ?? id),
        trackId:
          current.selection.trackId === null
            ? null
            : (mapping.get(current.selection.trackId) ?? current.selection.trackId),
      },
    }));
  },
  dropFromSelection: (existing) => {
    set((current) => {
      const clipIds = current.selection.clipIds.filter((id) => existing.has(id));
      const trackId =
        current.selection.trackId !== null && existing.has(current.selection.trackId)
          ? current.selection.trackId
          : null;
      if (
        clipIds.length === current.selection.clipIds.length &&
        trackId === current.selection.trackId
      ) {
        return current;
      }
      return { selection: { clipIds, trackId } };
    });
  },
  setPlayhead: (ms) => {
    set({ playheadMs: Math.max(0, Math.round(ms)) });
  },
  setPlaying: (playing) => {
    set(playing ? { playing } : { playing, shuttle: 0 });
  },
  setShuttle: (rate) => {
    set({ shuttle: rate, playing: rate !== 0 });
  },
  setZoom: (pxPerSecond) => {
    set({ pxPerSecond: clampZoom(pxPerSecond) });
  },
  toggleSnapping: () => {
    set((current) => ({ snapping: !current.snapping }));
  },
  setChatPercent: (percent) => {
    set({ chatPercent: clampChatPercent(percent) });
  },
  setChatOpen: (open) => {
    set({ chatOpen: open });
  },
  setShortcutsOpen: (open) => {
    set({ shortcutsOpen: open });
  },
  setExportOpen: (open) => {
    set({ exportOpen: open });
  },
  setDrag: (drag) => {
    set({ drag });
  },
  reset: () => {
    set(initialState);
  },
}));
