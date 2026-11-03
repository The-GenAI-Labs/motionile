"use client";

import { HashtagField } from "@/features/publish-composer/components/hashtag-field";
import { RadioField } from "@/features/publish-composer/components/radio-field";
import {
  SelectSetting,
  SwitchSetting,
  useSetting,
} from "@/features/publish-composer/components/settings/setting-controls";
import {
  youtubeCategories,
  youtubePrivacyOptions,
} from "@/features/publish-composer/schemas/composer.schema";

const kidsOptions = [
  { value: "no", label: "No, this video is not made for kids" },
  { value: "yes", label: "Yes, this video is made for kids" },
] as const;

export function YouTubeSettings({ index }: { index: number }) {
  const privacy = useSetting(index, "privacy_status");
  const kids = useSetting(index, "made_for_kids");
  const tags = useSetting(index, "tags");
  const kidsValue = kids.value === true ? "yes" : kids.value === false ? "no" : null;
  return (
    <div className="space-y-4">
      <p className="rounded-md border bg-surface p-3 text-sm text-muted-foreground">
        Until Google has audited Motionile&apos;s YouTube access, uploads are kept private whatever
        you choose here. The publication page tells you when that happens.
      </p>
      <RadioField
        name={`youtube-${String(index)}-privacy`}
        legend="Who can watch"
        value={typeof privacy.value === "string" ? privacy.value : null}
        options={youtubePrivacyOptions}
        error={privacy.message}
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
