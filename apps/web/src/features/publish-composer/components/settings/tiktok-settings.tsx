"use client";

import { useId } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Switch } from "@/components/ui/switch";
import {
  SwitchSetting,
  useSetting,
} from "@/features/publish-composer/components/settings/setting-controls";
import {
  SELF_ONLY,
  tiktokPrivacyOptions,
} from "@/features/publish-composer/schemas/composer.schema";
import { ConnectedAvatar } from "@/features/publishing/components/connected-avatar";
import type { PublishingAccount } from "@/features/publishing/types/publishing.types";

export const MUSIC_USAGE_URL =
  "https://www.tiktok.com/legal/page/global/music-usage-confirmation/en";
export const BRANDED_CONTENT_URL = "https://www.tiktok.com/legal/page/global/bc-policy/en";

interface TikTokSettingsProps {
  index: number;
  account: Pick<PublishingAccount, "displayName" | "handle" | "avatarUrl">;
}

function ExternalLink({ href, children }: { href: string; children: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="rounded-sm underline underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
    >
      {children}
    </a>
  );
}

export function TikTokConsent({ branded }: { branded: boolean }) {
  return (
    <p className="text-xs text-muted-foreground">
      {branded ? (
        <>
          By posting, you agree to TikTok&apos;s{" "}
          <ExternalLink href={BRANDED_CONTENT_URL}>Branded Content Policy</ExternalLink> and{" "}
          <ExternalLink href={MUSIC_USAGE_URL}>Music Usage Confirmation</ExternalLink>.
        </>
      ) : (
        <>
          By posting, you agree to TikTok&apos;s{" "}
          <ExternalLink href={MUSIC_USAGE_URL}>Music Usage Confirmation</ExternalLink>.
        </>
      )}
    </p>
  );
}

export function TikTokSettings({ index, account }: TikTokSettingsProps) {
  const privacyId = useId();
  const disclosureId = useId();
  const ownId = useId();
  const brandedId = useId();
  const privacy = useSetting(index, "privacy_level");
  const disclosure = useSetting(index, "ui_commercial_disclosure");
  const own = useSetting(index, "brand_organic_toggle");
  const branded = useSetting(index, "brand_content_toggle");
  const disclosed = disclosure.value === true;
  const brandedOn = disclosed && branded.value === true;
  const name = account.displayName ?? account.handle ?? "your TikTok account";

  const setDisclosure = (next: boolean) => {
    disclosure.set(next);
    if (!next) {
      own.set(false);
      branded.set(false);
    }
  };

  const setBranded = (next: boolean) => {
    branded.set(next);
    if (next && privacy.value === SELF_ONLY) {
      privacy.set("");
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3 rounded-md border bg-surface p-3">
        <ConnectedAvatar name={name} url={account.avatarUrl} />
        <p className="text-sm">
          Posting to <span className="font-semibold">{name}</span>
          {account.handle === null || account.handle === undefined ? null : (
            <span className="text-muted-foreground">{` (${account.handle})`}</span>
          )}
        </p>
      </div>
      <p className="text-xs text-muted-foreground">
        TikTok applies your own account settings. A comment, Duet or Stitch setting you turned off
        in TikTok stays off.
      </p>
      <div className="space-y-2">
        <Label htmlFor={privacyId}>Who can view this video</Label>
        <NativeSelect
          id={privacyId}
          value={typeof privacy.value === "string" ? privacy.value : ""}
          aria-invalid={privacy.message !== undefined}
          aria-describedby={privacy.message === undefined ? undefined : `${privacyId}-message`}
          onChange={(event) => {
            privacy.set(event.target.value);
          }}
        >
          <option value="" disabled>
            Choose who can view this video
          </option>
          {tiktokPrivacyOptions.map((option) => (
            <option
              key={option.value}
              value={option.value}
              disabled={brandedOn && option.value === SELF_ONLY}
            >
              {option.label}
            </option>
          ))}
        </NativeSelect>
        {brandedOn ? (
          <p className="text-xs text-muted-foreground">
            Branded content cannot be set to Only me, so that option is unavailable.
          </p>
        ) : null}
        {privacy.message === undefined ? null : (
          <p id={`${privacyId}-message`} role="alert" className="text-sm text-destructive">
            {privacy.message}
          </p>
        )}
      </div>
      <fieldset className="space-y-3">
        <legend className="text-sm font-medium">Allow viewers to</legend>
        <SwitchSetting index={index} settingKey="disable_comment" label="Comment" inverted />
        <SwitchSetting index={index} settingKey="disable_duet" label="Duet" inverted />
        <SwitchSetting index={index} settingKey="disable_stitch" label="Stitch" inverted />
      </fieldset>
      <div className="space-y-3">
        <div className="flex items-start gap-3">
          <Switch id={disclosureId} checked={disclosed} onCheckedChange={setDisclosure} />
          <div className="space-y-0.5">
            <Label htmlFor={disclosureId}>Disclose commercial content</Label>
            <p className="text-xs text-muted-foreground">
              Turn this on if the video promotes a brand, product or service.
            </p>
          </div>
        </div>
        {disclosed ? (
          <fieldset className="space-y-2 pl-1" aria-describedby={`${disclosureId}-message`}>
            <legend className="text-sm font-medium">What does the video promote?</legend>
            <div className="flex items-center gap-2">
              <Checkbox
                id={ownId}
                checked={own.value === true}
                onCheckedChange={(next) => {
                  own.set(next === true);
                }}
              />
              <Label htmlFor={ownId}>Your brand</Label>
            </div>
            <div className="flex items-center gap-2">
              <Checkbox
                id={brandedId}
                checked={branded.value === true}
                onCheckedChange={(next) => {
                  setBranded(next === true);
                }}
              />
              <Label htmlFor={brandedId}>Branded content</Label>
            </div>
            {branded.message === undefined ? null : (
              <p id={`${disclosureId}-message`} role="alert" className="text-sm text-destructive">
                {branded.message}
              </p>
            )}
          </fieldset>
        ) : null}
      </div>
      <p className="text-xs text-muted-foreground">
        Motionile marks the video as AI-generated content on TikTok.
      </p>
    </div>
  );
}
