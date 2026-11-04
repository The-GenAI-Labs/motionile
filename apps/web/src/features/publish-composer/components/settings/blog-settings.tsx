"use client";

import { RadioField } from "@/features/publish-composer/components/radio-field";
import {
  SwitchSetting,
  TextSetting,
  useSetting,
} from "@/features/publish-composer/components/settings/setting-controls";
import {
  articleStatusOptions,
  canonicalModes,
  MAX_CUSTOM_URL_CHARS,
} from "@/features/publish-composer/schemas/composer.schema";

export function BlogSettings({ index }: { index: number }) {
  const status = useSetting(index, "status");
  const canonical = useSetting(index, "ui_canonical_mode");
  const embed = useSetting(index, "embedVideo");
  const mode = typeof canonical.value === "string" ? canonical.value : "none";
  const usesSharePage = embed.value === true || mode === "share";
  return (
    <div className="space-y-4">
      <RadioField
        name={`blog-${String(index)}-status`}
        legend="When you publish"
        value={typeof status.value === "string" ? status.value : null}
        options={articleStatusOptions}
        error={status.message}
        onChange={status.set}
      />
      <SwitchSetting
        index={index}
        settingKey="embedVideo"
        label="Embed the video in the article"
        description="Uses the YouTube video when you publish there too, otherwise your Motionile share page."
      />
      <RadioField
        name={`blog-${String(index)}-canonical`}
        legend="Canonical link"
        hint="Tells search engines which address is the original of this article."
        value={mode}
        options={canonicalModes}
        onChange={canonical.set}
      />
      {mode === "custom" ? (
        <TextSetting
          index={index}
          settingKey="canonicalUrl"
          label="Canonical address"
          placeholder="https://example.com/my-article"
          type="url"
          maxLength={MAX_CUSTOM_URL_CHARS}
        />
      ) : null}
      {usesSharePage ? (
        <SwitchSetting
          index={index}
          settingKey="shareAllowIndexing"
          label="Let search engines index the Motionile share page"
          description="Off by default. Only used when the article links to the share page."
        />
      ) : null}
    </div>
  );
}
