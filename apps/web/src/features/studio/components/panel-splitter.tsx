"use client";

import type { KeyboardEvent, PointerEvent } from "react";

import {
  CHAT_MAX_PERCENT,
  CHAT_MIN_PERCENT,
  clampChatPercent,
} from "@/features/studio/store/studio-editor.store";

const SMALL_STEP = 1;
const LARGE_STEP = 5;

export const splitterKeyTarget = (
  key: string,
  shiftKey: boolean,
  current: number,
): number | null => {
  const step = shiftKey ? LARGE_STEP : SMALL_STEP;
  switch (key) {
    case "ArrowLeft":
    case "ArrowDown":
      return clampChatPercent(current - step);
    case "ArrowRight":
    case "ArrowUp":
      return clampChatPercent(current + step);
    case "PageDown":
      return clampChatPercent(current - LARGE_STEP);
    case "PageUp":
      return clampChatPercent(current + LARGE_STEP);
    case "Home":
      return CHAT_MIN_PERCENT;
    case "End":
      return CHAT_MAX_PERCENT;
    default:
      return null;
  }
};

interface PanelSplitterProps {
  percent: number;
  controls: string;
  onChange: (percent: number) => void;
  onCommit: (percent: number) => void;
}

export function PanelSplitter({ percent, controls, onChange, onCommit }: PanelSplitterProps) {
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = splitterKeyTarget(event.key, event.shiftKey, percent);
    if (target === null) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    onChange(target);
    onCommit(target);
  };

  const percentAt = (event: PointerEvent<HTMLDivElement>): number => {
    const parent = event.currentTarget.parentElement;
    const bounds = parent?.getBoundingClientRect();
    if (bounds === undefined || bounds.width === 0) {
      return percent;
    }
    return clampChatPercent(((event.clientX - bounds.left) / bounds.width) * 100);
  };

  return (
    <div
      role="separator"
      tabIndex={0}
      aria-orientation="vertical"
      aria-label="Resize the assistant panel"
      aria-controls={controls}
      aria-valuenow={percent}
      aria-valuemin={CHAT_MIN_PERCENT}
      aria-valuemax={CHAT_MAX_PERCENT}
      aria-valuetext={`Assistant panel ${percent.toString()} percent of the width`}
      className="group relative z-10 w-1.5 shrink-0 cursor-col-resize touch-none bg-border outline-none hover:bg-ring focus-visible:bg-ring focus-visible:ring-[3px] focus-visible:ring-ring"
      onKeyDown={onKeyDown}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) {
          onChange(percentAt(event));
        }
      }}
      onPointerUp={(event) => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) {
          event.currentTarget.releasePointerCapture(event.pointerId);
          onCommit(percentAt(event));
        }
      }}
    />
  );
}
