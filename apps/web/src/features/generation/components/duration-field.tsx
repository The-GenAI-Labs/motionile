"use client";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Slider } from "@/components/ui/slider";
import {
  DURATION_MAX_SECONDS,
  DURATION_MIN_SECONDS,
  DURATION_STEP_SECONDS,
} from "@/features/generation/schemas/generation.schema";

interface DurationFieldProps {
  value: number;
  onChange: (seconds: number) => void;
  min?: number;
  max?: number;
  presets?: readonly number[];
  error?: string | null;
}

export function DurationField({
  value,
  onChange,
  min = DURATION_MIN_SECONDS,
  max = DURATION_MAX_SECONDS,
  presets = [],
  error = null,
}: DurationFieldProps) {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <Label id="duration-label">Length</Label>
        <output aria-live="polite" className="font-mono text-sm">
          {`${String(value)} seconds`}
        </output>
      </div>
      <Slider
        min={min}
        max={max}
        step={DURATION_STEP_SECONDS}
        value={[value]}
        thumbLabel="Video length in seconds"
        thumbValueText={`${String(value)} seconds`}
        onValueChange={([next = value]) => {
          onChange(next);
        }}
      />
      <div
        className="flex justify-between font-mono text-xs text-muted-foreground"
        aria-hidden="true"
      >
        <span>{min} s</span>
        <span>{max} s</span>
      </div>
      {presets.length > 0 ? (
        <div
          role="group"
          aria-label="Suggested lengths for this video type"
          className="flex flex-wrap gap-2"
        >
          {presets.map((seconds) => (
            <Button
              key={seconds}
              type="button"
              variant="outline"
              size="sm"
              aria-pressed={seconds === value}
              className="font-mono aria-pressed:border-ring aria-pressed:bg-elevated"
              onClick={() => {
                onChange(seconds);
              }}
            >
              {`${String(seconds)} s`}
            </Button>
          ))}
        </div>
      ) : null}
      {error === null ? null : (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
