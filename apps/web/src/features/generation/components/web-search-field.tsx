"use client";

import { useId } from "react";

import { webSearchChoices } from "@/features/generation/schemas/generation.schema";
import type { WebSearchMode } from "@/features/generation/types/generation.types";

interface WebSearchFieldProps {
  value: WebSearchMode;
  onChange: (mode: WebSearchMode) => void;
  premiumCredits: number | null;
}

export function WebSearchField({ value, onChange, premiumCredits }: WebSearchFieldProps) {
  const name = useId();
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium">Web search</legend>
      <p className="text-xs text-muted-foreground">
        {premiumCredits === null || premiumCredits === 0
          ? "Let Motionile look up current facts and cite the pages it used."
          : `Let Motionile look up current facts and cite the pages it used. A search adds ${String(premiumCredits)} credits and is only charged when it runs.`}
      </p>
      <div className="grid gap-2 sm:grid-cols-3">
        {webSearchChoices.map((choice) => (
          <label key={choice.value} className="cursor-pointer">
            <input
              type="radio"
              name={name}
              value={choice.value}
              checked={choice.value === value}
              className="peer sr-only"
              onChange={() => {
                onChange(choice.value);
              }}
            />
            <span className="flex h-full flex-col gap-1 rounded-lg border bg-surface p-3 transition-colors peer-checked:border-ring peer-checked:bg-elevated peer-focus-visible:ring-[3px] peer-focus-visible:ring-ring hover:bg-elevated">
              <span className="text-sm font-medium">{choice.label}</span>
              <span className="text-xs text-subtle-foreground">{choice.description}</span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
