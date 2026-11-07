"use client";

import { LockIcon } from "lucide-react";
import { useEffect, useId } from "react";

import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import type { AiDisclosure } from "@/features/library/types/library.types";
import { useSetting } from "@/features/publish-composer/components/settings/setting-controls";
import {
  DISCLOSURE_SETTING,
  disclosureDescription,
  disclosureLabel,
  disclosureState,
} from "@/features/publish-composer/disclosure";
import type { TargetDisclosure } from "@/features/publish-composer/types/composer.types";
import { platformInfo } from "@/features/publishing/platforms";
import type { Platform } from "@/features/publishing/types/publishing.types";

interface DisclosureSettingProps {
  index: number;
  platform: Platform;
  jobDisclosure: AiDisclosure;
  view: TargetDisclosure | undefined;
}

export function DisclosureSetting({
  index,
  platform,
  jobDisclosure,
  view,
}: DisclosureSettingProps) {
  const id = useId();
  const setting = useSetting(index, DISCLOSURE_SETTING);
  const state = disclosureState(platform, jobDisclosure, view);
  const checked = state.locked || setting.value === true;
  const mustTurnOn = state.locked && setting.value !== true;
  const { set } = setting;
  useEffect(() => {
    if (mustTurnOn) {
      set(true);
    }
  }, [mustTurnOn, set]);
  const name = platformInfo[platform].name;
  const describedBy = [`${id}-description`, state.reason === null ? null : `${id}-reason`]
    .filter((item) => item !== null)
    .join(" ");
  return (
    <fieldset className="space-y-2 rounded-md border bg-background p-3">
      <legend className="px-1 text-sm font-medium">AI disclosure</legend>
      <div className="flex items-start gap-3">
        <Switch
          id={id}
          checked={checked}
          disabled={state.locked}
          aria-describedby={describedBy}
          onCheckedChange={(next) => {
            set(next);
          }}
        />
        <div className="space-y-1">
          <Label htmlFor={id} className="flex items-center gap-1.5">
            {disclosureLabel(state.method)}
            {state.locked ? <LockIcon aria-hidden="true" className="size-3.5" /> : null}
          </Label>
          <p id={`${id}-description`} className="text-xs text-muted-foreground">
            {disclosureDescription(platform, name, state.method, jobDisclosure)}
          </p>
          {state.reason === null ? null : (
            <p id={`${id}-reason`} className="text-xs text-subtle-foreground">
              {state.reason}
            </p>
          )}
        </div>
      </div>
      {setting.message === undefined ? null : (
        <p role="alert" className="text-sm text-destructive">
          {setting.message}
        </p>
      )}
    </fieldset>
  );
}
