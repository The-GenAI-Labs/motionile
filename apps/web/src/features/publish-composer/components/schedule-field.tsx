"use client";

import { useId } from "react";
import { get, useFormContext, useWatch } from "react-hook-form";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { RadioField } from "@/features/publish-composer/components/radio-field";
import { localInputValue } from "@/features/publish-composer/hooks/use-time-zone";
import type {
  ComposerFormValues,
  ScheduleMode,
} from "@/features/publish-composer/types/composer.types";

const MINUTE_MS = 60_000;
const DEFAULT_LEAD_MINUTES = 60;

const modeOptions = [
  { value: "now", label: "Publish now" },
  { value: "later", label: "Schedule for later" },
] as const;

export function ScheduleField({ timeZone }: { timeZone: string }) {
  const id = useId();
  const { control, setValue, getValues, register, formState } =
    useFormContext<ComposerFormValues>();
  const mode = useWatch({ control, name: "scheduleMode" });
  const problem = (get(formState.errors, "scheduledLocal") as { message?: string } | undefined)
    ?.message;

  const choose = (next: string) => {
    const scheduleMode: ScheduleMode = next === "later" ? "later" : "now";
    setValue("scheduleMode", scheduleMode, { shouldDirty: true });
    if (scheduleMode === "later" && getValues("scheduledLocal") === "") {
      setValue(
        "scheduledLocal",
        localInputValue(new Date(Date.now() + DEFAULT_LEAD_MINUTES * MINUTE_MS)),
        { shouldDirty: true },
      );
    }
  };

  return (
    <div className="space-y-3">
      <RadioField
        name={`${id}-mode`}
        legend="When to publish"
        value={mode}
        options={modeOptions}
        onChange={choose}
      />
      {mode === "later" ? (
        <div className="space-y-2">
          <Label htmlFor={`${id}-when`}>Date and time</Label>
          <Input
            id={`${id}-when`}
            type="datetime-local"
            className="max-w-64"
            aria-invalid={problem !== undefined}
            aria-describedby={`${id}-zone${problem === undefined ? "" : ` ${id}-message`}`}
            {...register("scheduledLocal")}
          />
          <p id={`${id}-zone`} className="text-xs text-muted-foreground">
            {`Times use your time zone: ${timeZone}.`}
          </p>
          {problem === undefined ? null : (
            <p id={`${id}-message`} role="alert" className="text-sm text-destructive">
              {problem}
            </p>
          )}
        </div>
      ) : null}
    </div>
  );
}
