"use client";

import { useId } from "react";
import { get, useFormContext, useWatch } from "react-hook-form";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Switch } from "@/components/ui/switch";
import type {
  ComposerFormValues,
  SettingValue,
} from "@/features/publish-composer/types/composer.types";

export const useSetting = (index: number, key: string) => {
  const { control, setValue, formState } = useFormContext<ComposerFormValues>();
  const path = `targets.${index}.settings.${key}` as const;
  const value: SettingValue | undefined = useWatch({ control, name: path });
  const problem = get(formState.errors, path) as { message?: string } | undefined;
  return {
    value,
    message: problem?.message,
    set: (next: SettingValue) => {
      setValue(path, next, { shouldDirty: true, shouldValidate: formState.isSubmitted });
    },
  };
};

interface SwitchSettingProps {
  index: number;
  settingKey: string;
  label: string;
  description?: string;
  inverted?: boolean;
  lockedOff?: boolean;
}

export function SwitchSetting({
  index,
  settingKey,
  label,
  description,
  inverted = false,
  lockedOff = false,
}: SwitchSettingProps) {
  const id = useId();
  const { value, set } = useSetting(index, settingKey);
  const stored = value === true;
  return (
    <div className="flex items-start gap-3">
      <Switch
        id={id}
        checked={lockedOff ? false : inverted ? !stored : stored}
        disabled={lockedOff}
        aria-describedby={description === undefined ? undefined : `${id}-description`}
        onCheckedChange={(next) => {
          set(inverted ? !next : next);
        }}
      />
      <div className="space-y-0.5">
        <Label htmlFor={id}>{label}</Label>
        {description === undefined ? null : (
          <p id={`${id}-description`} className="text-xs text-muted-foreground">
            {description}
          </p>
        )}
      </div>
    </div>
  );
}

interface SelectSettingProps {
  index: number;
  settingKey: string;
  label: string;
  options: readonly { value: string; label: string }[];
}

export function SelectSetting({ index, settingKey, label, options }: SelectSettingProps) {
  const id = useId();
  const { value, message, set } = useSetting(index, settingKey);
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect
        id={id}
        value={typeof value === "string" ? value : ""}
        aria-invalid={message !== undefined}
        aria-describedby={message === undefined ? undefined : `${id}-message`}
        onChange={(event) => {
          set(event.target.value);
        }}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </NativeSelect>
      {message === undefined ? null : (
        <p id={`${id}-message`} role="alert" className="text-sm text-destructive">
          {message}
        </p>
      )}
    </div>
  );
}

interface TextSettingProps {
  index: number;
  settingKey: string;
  label: string;
  hint?: string;
  placeholder?: string;
  maxLength: number;
  type?: "text" | "url" | "number";
}

export function TextSetting({
  index,
  settingKey,
  label,
  hint,
  placeholder,
  maxLength,
  type = "text",
}: TextSettingProps) {
  const id = useId();
  const { value, message, set } = useSetting(index, settingKey);
  const describedBy = [
    hint === undefined ? null : `${id}-hint`,
    message === undefined ? null : `${id}-message`,
  ]
    .filter((item) => item !== null)
    .join(" ");
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        type={type}
        value={typeof value === "string" ? value : ""}
        maxLength={maxLength}
        placeholder={placeholder}
        autoComplete="off"
        inputMode={type === "number" ? "decimal" : undefined}
        aria-invalid={message !== undefined}
        aria-describedby={describedBy === "" ? undefined : describedBy}
        onChange={(event) => {
          set(event.target.value);
        }}
      />
      {hint === undefined ? null : (
        <p id={`${id}-hint`} className="text-xs text-muted-foreground">
          {hint}
        </p>
      )}
      {message === undefined ? null : (
        <p id={`${id}-message`} role="alert" className="text-sm text-destructive">
          {message}
        </p>
      )}
    </div>
  );
}
