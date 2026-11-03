"use client";

import { useId } from "react";

import { HashtagField } from "@/features/publish-composer/components/hashtag-field";
import { RadioField } from "@/features/publish-composer/components/radio-field";
import { LimitsStatus } from "@/features/publish-composer/components/settings/limits-status";
import {
  isPrivacyIssue,
  PrivacyIssues,
} from "@/features/publish-composer/components/settings/privacy-issues";
import {
  SelectSetting,
  SwitchSetting,
  useSetting,
} from "@/features/publish-composer/components/settings/setting-controls";
import {
  youtubeCategories,
  youtubePrivacyOptions,
} from "@/features/publish-composer/schemas/composer.schema";
import type { ValidationIssue } from "@/features/publish-composer/types/composer.types";
import type { AccountLimitsState } from "@/features/publishing/hooks/use-account-limits";

const kidsOptions = [
  { value: "no", label: "No, this video is not made for kids" },
  { value: "yes", label: "Yes, this video is made for kids" },
] as const;

interface YouTubeSettingsProps {
  index: number;
  accountName: string;
  limits: AccountLimitsState | undefined;
  issues: readonly ValidationIssue[];
}

export function YouTubeSettings({ index, accountName, limits, issues }: YouTubeSettingsProps) {
  const issueId = useId();
  const privacy = useSetting(index, "privacy_status");
  const kids = useSetting(index, "made_for_kids");
  const tags = useSetting(index, "tags");
  const kidsValue = kids.value === true ? "yes" : kids.value === false ? "no" : null;
  return (
    <div className="space-y-4">
      <LimitsStatus state={limits} accountName={accountName} platformName="YouTube" />
      {limits?.data?.audited === false ? (
        <p className="rounded-md border bg-surface p-3 text-sm text-muted-foreground">
          Until Google has audited Motionile&apos;s YouTube access, uploads are kept private
          whatever you choose here. The publication page tells you when that happens.
        </p>
      ) : null}
      <RadioField
        name={`youtube-${String(index)}-privacy`}
        legend="Who can watch"
        value={typeof privacy.value === "string" ? privacy.value : null}
        options={youtubePrivacyOptions}
        error={privacy.message}
        notes={<PrivacyIssues id={issueId} issues={issues.filter(isPrivacyIssue)} />}
        onChange={privacy.set}
      />
      <RadioField
        name={`youtube-${String(index)}-kids`}
        legend="Is this video made for kids?"
        hint="YouTube requires an answer for every upload."
        value={kidsValue}
        options={kidsOptions}
        error={kids.message}
        onChange={(next) => {
          kids.set(next === "yes");
        }}
      />
      <SelectSetting
        index={index}
        settingKey="category_id"
        label="Category"
        options={youtubeCategories}
      />
      <HashtagField
        id={`youtube-${String(index)}-tags`}
        label="Video tags"
        prefix=""
        max={null}
        value={Array.isArray(tags.value) ? tags.value : []}
        onChange={tags.set}
      />
      <SwitchSetting
        index={index}
        settingKey="contains_synthetic_media"
        label="Tell viewers the video uses AI-generated narration or visuals"
      />
    </div>
  );
}
