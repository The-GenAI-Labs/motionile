"use client";

import { BlogSettings } from "@/features/publish-composer/components/settings/blog-settings";
import {
  FacebookSettings,
  InstagramSettings,
  LinkedInSettings,
  ThreadsSettings,
  XSettings,
} from "@/features/publish-composer/components/settings/social-settings";
import { TikTokSettings } from "@/features/publish-composer/components/settings/tiktok-settings";
import { YouTubeSettings } from "@/features/publish-composer/components/settings/youtube-settings";
import type { ValidationIssue } from "@/features/publish-composer/types/composer.types";
import type { AccountLimitsState } from "@/features/publishing/hooks/use-account-limits";
import { platformInfo } from "@/features/publishing/platforms";
import type { PublishingAccount } from "@/features/publishing/types/publishing.types";

interface TargetSettingsPanelProps {
  index: number;
  account: PublishingAccount;
  limits: AccountLimitsState | undefined;
  issues: readonly ValidationIssue[];
  blockers: readonly string[];
}

const nameOf = (account: PublishingAccount): string =>
  account.displayName ?? account.handle ?? platformInfo[account.platform].name;

function PlatformSettings({ index, account, limits, issues, blockers }: TargetSettingsPanelProps) {
  switch (account.platform) {
    case "youtube":
      return (
        <YouTubeSettings
          index={index}
          accountName={nameOf(account)}
          limits={limits}
          issues={issues}
        />
      );
    case "tiktok":
      return (
        <TikTokSettings
          index={index}
          account={account}
          limits={limits}
          issues={issues}
          blockers={blockers}
        />
      );
    case "instagram":
      return <InstagramSettings index={index} accountName={nameOf(account)} limits={limits} />;
    case "facebook":
      return <FacebookSettings index={index} />;
    case "linkedin":
      return <LinkedInSettings index={index} account={account} />;
    case "threads":
      return <ThreadsSettings index={index} />;
    case "x":
      return <XSettings index={index} />;
    case "devto":
    case "hashnode":
    case "wordpress":
    case "ghost":
    case "blogger":
      return <BlogSettings index={index} />;
  }
}

export function TargetSettingsPanel(props: TargetSettingsPanelProps) {
  const name = platformInfo[props.account.platform].name;
  return (
    <section
      aria-label={`${name} settings`}
      className="space-y-3 rounded-md border bg-background p-3"
    >
      <h4 className="text-sm font-medium">{`${name} settings`}</h4>
      <PlatformSettings {...props} />
    </section>
  );
}
