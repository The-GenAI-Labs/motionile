"use client";

import { useEffect, useId } from "react";
import { useFormContext } from "react-hook-form";

import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Switch } from "@/components/ui/switch";
import { LimitsStatus } from "@/features/publish-composer/components/settings/limits-status";
import {
  isPrivacyIssue,
  PrivacyIssues,
} from "@/features/publish-composer/components/settings/privacy-issues";
import {
  SwitchSetting,
  useSetting,
} from "@/features/publish-composer/components/settings/setting-controls";
import {
  SELF_ONLY,
  tiktokPrivacyOptions,
} from "@/features/publish-composer/schemas/composer.schema";
import type {
  ComposerFormValues,
  ValidationIssue,
} from "@/features/publish-composer/types/composer.types";
import { ConnectedAvatar } from "@/features/publishing/components/connected-avatar";
import type { AccountLimitsState } from "@/features/publishing/hooks/use-account-limits";
import type {
  AccountLimits,
  PublishingAccount,
} from "@/features/publishing/types/publishing.types";

export const MUSIC_USAGE_URL =
  "https://www.tiktok.com/legal/page/global/music-usage-confirmation/en";
export const BRANDED_CONTENT_URL = "https://www.tiktok.com/legal/page/global/bc-policy/en";

type TikTokCreator = NonNullable<AccountLimits["creator"]>;

interface TikTokSettingsProps {
  index: number;
  account: Pick<PublishingAccount, "displayName" | "handle" | "avatarUrl">;
  limits: AccountLimitsState | undefined;
  issues: readonly ValidationIssue[];
  blockers: readonly string[];
}

const privacyLabels: Readonly<Record<string, string>> = Object.fromEntries(
  tiktokPrivacyOptions.map((option) => [option.value, option.label]),
);

const privacyLabel = (value: string): string =>
  privacyLabels[value] ??
  value
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/^./, (letter) => letter.toUpperCase());

const interactionSettings = [
  { key: "disable_comment", label: "Comment" },
  { key: "disable_duet", label: "Duet" },
  { key: "disable_stitch", label: "Stitch" },
] as const;

const creatorLocks = (creator: TikTokCreator | null | undefined): Record<string, boolean> => ({
  disable_comment: creator?.commentDisabled === true,
  disable_duet: creator?.duetDisabled === true,
  disable_stitch: creator?.stitchDisabled === true,
});

const settingPath = (index: number, key: string) => `targets.${index}.settings.${key}` as const;

const useCreatorConstraints = (index: number, creator: TikTokCreator | null | undefined) => {
  const { getValues, setValue } = useFormContext<ComposerFormValues>();
  useEffect(() => {
    if (creator === null || creator === undefined) {
      return;
    }
    const options = { shouldDirty: true } as const;
    for (const [key, locked] of Object.entries(creatorLocks(creator))) {
      if (locked && getValues(settingPath(index, key)) !== true) {
        setValue(settingPath(index, key), true, options);
      }
    }
    const chosen = getValues(settingPath(index, "privacy_level"));
    if (
      typeof chosen === "string" &&
      chosen !== "" &&
      !creator.privacyLevelOptions.includes(chosen)
    ) {
      setValue(settingPath(index, "privacy_level"), "", options);
    }
  }, [creator, index, getValues, setValue]);
};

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

export function TikTokSettings({ index, account, limits, issues, blockers }: TikTokSettingsProps) {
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
  const data = limits?.data;
  const creator = data?.creator;
  useCreatorConstraints(index, creator);
  const locks = creatorLocks(creator);
  const name = creator?.nickname ?? account.displayName ?? account.handle ?? "your TikTok account";
  const username = creator?.username ?? account.handle ?? null;
  const allowed = creator?.privacyLevelOptions ?? data?.privacyOptions ?? [];
  const loaded = data !== undefined;
  const issueId = `${privacyId}-issues`;
  const describedBy = [
    privacy.message === undefined ? null : `${privacyId}-message`,
    issues.some(isPrivacyIssue) ? issueId : null,
  ]
    .filter((item) => item !== null)
    .join(" ");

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
        <ConnectedAvatar name={name} url={creator?.avatarUrl ?? account.avatarUrl} />
        <p className="text-sm">
          Posting to <span className="font-semibold">{name}</span>
          {username === null ? null : (
            <span className="text-muted-foreground">{` (${username})`}</span>
          )}
        </p>
      </div>
      <LimitsStatus state={limits} accountName={name} platformName="TikTok" />
      {data?.audited === false ? (
        <p className="rounded-md border bg-surface p-3 text-sm text-muted-foreground">
          Until TikTok has audited Motionile, every post is kept private (Only me) whatever you
          choose here. The publication page tells you when that happens.
        </p>
      ) : null}
      {blockers.map((message) => (
        <p key={message} role="alert" className="text-sm text-destructive">
          {message}
        </p>
      ))}
      <div className="space-y-2">
        <Label htmlFor={privacyId}>Who can view this video</Label>
        <NativeSelect
          id={privacyId}
          value={typeof privacy.value === "string" ? privacy.value : ""}
          disabled={!loaded || allowed.length === 0}
          aria-invalid={privacy.message !== undefined}
          aria-describedby={describedBy === "" ? undefined : describedBy}
          onChange={(event) => {
            privacy.set(event.target.value);
          }}
        >
          <option value="" disabled>
            {loaded ? "Choose who can view this video" : "Loading the options for this account"}
          </option>
          {allowed.map((option) => (
            <option key={option} value={option} disabled={brandedOn && option === SELF_ONLY}>
              {privacyLabel(option)}
            </option>
          ))}
        </NativeSelect>
        {loaded && allowed.length === 0 ? (
          <p role="alert" className="text-sm text-destructive">
            TikTok did not offer any privacy option for this account, so it cannot publish now.
          </p>
        ) : null}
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
        <PrivacyIssues id={issueId} issues={issues} />
      </div>
      <fieldset className="space-y-3">
        <legend className="text-sm font-medium">Allow viewers to</legend>
        {interactionSettings.map(({ key, label }) => (
          <SwitchSetting
            key={key}
            index={index}
            settingKey={key}
            label={label}
            inverted
            lockedOff={locks[key] === true}
            {...(locks[key] === true
              ? { description: "Turned off in your TikTok settings, so it cannot be allowed here." }
              : {})}
          />
        ))}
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
