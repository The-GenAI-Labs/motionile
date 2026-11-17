"use client";

import { useEffect, useRef } from "react";

import {
  activatesTarget,
  isEditableTarget,
  type ShortcutAction,
  shortcutFor,
} from "@/features/studio/lib/shortcuts";

export type ShortcutHandlers = Partial<Record<ShortcutAction, () => void>>;

export const useEditorShortcuts = (handlers: ShortcutHandlers): void => {
  const latest = useRef(handlers);

  useEffect(() => {
    latest.current = handlers;
  });

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing || isEditableTarget(event.target)) {
        return;
      }
      const action = shortcutFor(event);
      if (action === null || (action === "toggle-play" && activatesTarget(event.target))) {
        return;
      }
      const handler = latest.current[action];
      if (handler === undefined) {
        return;
      }
      event.preventDefault();
      handler();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, []);
};
