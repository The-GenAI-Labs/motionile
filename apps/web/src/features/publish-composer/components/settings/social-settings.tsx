"use client";

import { RadioField } from "@/features/publish-composer/components/radio-field";
import {
  SwitchSetting,
  TextSetting,
  useSetting,
} from "@/features/publish-composer/components/settings/setting-controls";
import { linkedinVisibilityOptions } from "@/features/publish-composer/schemas/composer.schema";
import type { PublishingAccount } from "@/features/publishing/types/publishing.types";

export const THREADS_TOPIC_MAX = 50;

export function InstagramSettings({ index }: { index: number }) {
  return (
    <div className="space-y-4">
      <SwitchSetting
        index={index}
        settingKey="share_to_feed"
        label="Also share to your profile feed"
        description="Instagram decides the final placement of a Reel."
      />
      <TextSetting
        index={index}
        settingKey="ui_cover_seconds"
        label="Cover frame at (seconds)"
        hint="Leave empty to use the first frame."
        type="number"
        maxLength={8}
      />
      <SwitchSetting index={index} settingKey="is_ai_generated" label="Label as AI-generated" />
    </div>
  );
}

export function FacebookSettings({ index }: { index: number }) {
  return (
    <div className="space-y-4">
      <SwitchSetting index={index} settingKey="is_ai_generated" label="Label as AI-generated" />
    </div>
  );
}

export function ThreadsSettings({ index }: { index: number }) {
  return (
    <div className="space-y-4">
      <TextSetting
        index={index}
        settingKey="topic_tag"
        label="Topic tag"
        hint="Optional. One tag per post, without periods or ampersands. The first hashtag is used when this is empty."
        maxLength={THREADS_TOPIC_MAX}
      />
      <SwitchSetting index={index} settingKey="is_made_with_ai" label="Label as made with AI" />
    </div>
  );
}

export function XSettings({ index }: { index: number }) {
  return (
    <div className="space-y-4">
      <p className="text-xs text-muted-foreground">
        Posts that contain a link cost more to publish on X, so the credit estimate rises when your
        text holds a link.
      </p>
      <SwitchSetting index={index} settingKey="made_with_ai" label="Label as made with AI" />
      <SwitchSetting
        index={index}
        settingKey="paid_partnership"
        label="This post is a paid partnership"
      />
    </div>
  );
}

interface LinkedInSettingsProps {
  index: number;
  account: Pick<PublishingAccount, "accountType">;
}

export function LinkedInSettings({ index, account }: LinkedInSettingsProps) {
  const visibility = useSetting(index, "visibility");
  const options =
    account.accountType === "organization"
      ? linkedinVisibilityOptions.filter((option) => option.value !== "CONNECTIONS")
      : linkedinVisibilityOptions;
  return (
    <RadioField
      name={`linkedin-${String(index)}-visibility`}
      legend="Who can see this post"
      value={typeof visibility.value === "string" ? visibility.value : null}
      options={options}
      error={visibility.message}
      onChange={visibility.set}
    />
  );
}
