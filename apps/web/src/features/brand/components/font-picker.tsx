"use client";

import { useId } from "react";

import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { brandFontFamily, DEVANAGARI_SAMPLE, LATIN_SAMPLE } from "@/features/brand/fonts";
import type { BrandFont } from "@/features/brand/types/brand.types";

const categoryLabels = {
  sans: "Sans serif",
  serif: "Serif",
  display: "Display",
  mono: "Monospace",
} as const satisfies Record<BrandFont["category"], string>;

interface FontPickerProps {
  legend: string;
  fonts: readonly BrandFont[];
  value: string;
  onChange: (key: string) => void;
  weight: number;
  showDevanagari: boolean;
  error?: string | undefined;
}

export function FontPicker({
  legend,
  fonts,
  value,
  onChange,
  weight,
  showDevanagari,
  error,
}: FontPickerProps) {
  const name = useId();
  const errorId = useId();
  return (
    <fieldset className="space-y-2" aria-describedby={error === undefined ? undefined : errorId}>
      <legend className="text-sm font-medium">{legend}</legend>
      <div className="grid max-h-96 gap-2 overflow-y-auto pr-1 sm:grid-cols-2">
        {fonts.map((font) => {
          const devanagari = font.scripts.includes("devanagari");
          return (
            <label key={font.key} className="cursor-pointer">
              <input
                type="radio"
                name={name}
                value={font.key}
                checked={font.key === value}
                className="peer sr-only"
                onChange={() => {
                  onChange(font.key);
                }}
              />
              <span className="flex h-full flex-col gap-1 rounded-lg border bg-surface p-3 transition-colors peer-checked:border-ring peer-checked:bg-elevated peer-focus-visible:ring-[3px] peer-focus-visible:ring-ring hover:bg-elevated">
                <span className="flex flex-wrap items-center gap-2 text-sm font-medium">
                  {font.family}
                  <Badge variant="outline">{categoryLabels[font.category]}</Badge>
                  {devanagari ? <Badge variant="secondary">Devanagari</Badge> : null}
                </span>
                <span
                  aria-hidden="true"
                  className="truncate text-lg"
                  style={{ fontFamily: brandFontFamily(font.key), fontWeight: weight }}
                >
                  {LATIN_SAMPLE}
                </span>
                {showDevanagari && devanagari ? (
                  <span
                    aria-hidden="true"
                    lang="hi"
                    className="truncate text-lg"
                    style={{ fontFamily: brandFontFamily(font.key), fontWeight: weight }}
                  >
                    {DEVANAGARI_SAMPLE}
                  </span>
                ) : null}
                <span className="text-xs text-muted-foreground">{font.licenseName}</span>
              </span>
            </label>
          );
        })}
      </div>
      {error === undefined ? null : (
        <p id={errorId} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </fieldset>
  );
}

export function FontPickerSkeleton() {
  return <Skeleton role="status" aria-label="Loading fonts" className="h-48 w-full" />;
}
