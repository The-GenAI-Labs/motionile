"use client";

import { useId } from "react";

import { mediaChoices } from "@/features/generation/schemas/generation.schema";
import type { MediaOption } from "@/features/generation/types/generation.types";
import { formatCredits } from "@/lib/utils/format";

export interface MediaSwitches {
  mediaEnabled: boolean;
  generationEnabled: boolean;
  stockEnabled: boolean;
}

interface MediaOptionFieldProps {
  value: MediaOption;
  onChange: (value: MediaOption) => void;
  imageCredits: number | null;
  switches: MediaSwitches;
}

export const mediaNotice = ({
  mediaEnabled,
  generationEnabled,
  stockEnabled,
}: MediaSwitches): string | null => {
  if (!mediaEnabled) {
    return "Scene images are turned off right now, so every scene is drawn with shapes, text and charts.";
  }
  if (!generationEnabled && !stockEnabled) {
    return "Stock media and image generation are paused right now, so scenes are drawn without images.";
  }
  if (!generationEnabled) {
    return "Image generation is paused right now, so only stock media is used.";
  }
  return stockEnabled
    ? null
    : "Stock media is paused right now, so only generated illustrations are used.";
};

export function MediaOptionField({
  value,
  onChange,
  imageCredits,
  switches,
}: MediaOptionFieldProps) {
  const name = useId();
  const hintId = useId();
  const notice = mediaNotice(switches);
  return (
    <fieldset className="space-y-3" aria-describedby={hintId}>
      <legend className="text-sm font-medium">Images in scenes</legend>
      <p id={hintId} className="text-xs text-muted-foreground">
        Images never show real people, logos or readable text. Text, code, diagrams and charts are
        always drawn in code.
        {imageCredits !== null && imageCredits > 0
          ? ` Each generated image costs ${formatCredits(imageCredits)} credits and you pay only for images that are made.`
          : ""}
      </p>
      <div className="grid gap-2 sm:grid-cols-3">
        {mediaChoices.map((choice) => (
          <label key={choice.value} className="cursor-pointer">
            <input
              type="radio"
              name={name}
              value={choice.value}
              checked={choice.value === value}
              disabled={!switches.mediaEnabled && choice.value !== "none"}
              className="peer sr-only"
              onChange={() => {
                onChange(choice.value);
              }}
            />
            <span className="flex h-full flex-col gap-1 rounded-lg border bg-surface p-3 transition-colors peer-checked:border-ring peer-checked:bg-elevated peer-focus-visible:ring-[3px] peer-focus-visible:ring-ring peer-disabled:cursor-not-allowed peer-disabled:opacity-60 hover:bg-elevated">
              <span className="text-sm font-medium">{choice.label}</span>
              <span className="text-xs text-subtle-foreground">{choice.description}</span>
            </span>
          </label>
        ))}
      </div>
      {notice === null ? null : (
        <p role="status" className="text-xs text-muted-foreground">
          {notice}
        </p>
      )}
    </fieldset>
  );
}
