import type { TargetFormValues } from "@/features/publish-composer/types/composer.types";
import type { AccountLimitsState } from "@/features/publishing/hooks/use-account-limits";
import { platformName } from "@/features/publishing/platforms";
import type { Platform, PublishingAccount } from "@/features/publishing/types/publishing.types";
import { ApiError } from "@/lib/api/api-error";

export const RECONNECT_CODE = "account_needs_reconnect";

const LIMITED_PLATFORMS: ReadonlySet<Platform> = new Set(["youtube", "tiktok", "instagram"]);
const MS_PER_SECOND = 1000;

export const needsAccountLimits = (platform: Platform): boolean => LIMITED_PLATFORMS.has(platform);

export const needsReconnect = (error: unknown): boolean =>
  ApiError.from(error).code === RECONNECT_CODE;

export type LimitBlockerKind = "reconnect" | "unavailable" | "duration";

export interface LimitBlocker {
  accountId: string;
  kind: LimitBlockerKind;
  label: string;
  message: string;
}

interface BlockerInput {
  targets: readonly Pick<TargetFormValues, "accountId" | "platform">[];
  accounts: readonly PublishingAccount[];
  limits: readonly AccountLimitsState[];
  videoDurationMs: number | null;
}

const seconds = (milliseconds: number): string =>
  `${String(Math.ceil(milliseconds / MS_PER_SECOND))} seconds`;

export const limitBlockers = ({
  targets,
  accounts,
  limits,
  videoDurationMs,
}: BlockerInput): LimitBlocker[] =>
  targets.flatMap((target): LimitBlocker[] => {
    if (!needsAccountLimits(target.platform)) {
      return [];
    }
    const state = limits.find((item) => item.accountId === target.accountId);
    const account = accounts.find((item) => item.id === target.accountId);
    const label = `${platformName(target.platform)} (${account?.displayName ?? account?.handle ?? platformName(target.platform)})`;
    const blocker = (kind: LimitBlockerKind, message: string): LimitBlocker[] => [
      { accountId: target.accountId, kind, label, message },
    ];
    if (state?.isError === true && needsReconnect(state.error)) {
      return blocker("reconnect", "Reconnect this account in Connections.");
    }
    if (state?.data === undefined) {
      return state?.isError === true && target.platform === "tiktok"
        ? blocker("unavailable", "The account settings could not be loaded. Try again.")
        : [];
    }
    const maxSeconds = state.data.creator?.maxVideoPostDurationSec;
    if (
      target.platform === "tiktok" &&
      maxSeconds !== null &&
      maxSeconds !== undefined &&
      videoDurationMs !== null &&
      videoDurationMs > maxSeconds * MS_PER_SECOND
    ) {
      return blocker(
        "duration",
        `This video lasts ${seconds(videoDurationMs)}, but this account can post videos of up to ${seconds(maxSeconds * MS_PER_SECOND)}.`,
      );
    }
    return [];
  });

export const longestDurationMs = (
  renditions: readonly { durationMs?: number | null | undefined }[],
): number | null => {
  const lengths = renditions.flatMap((rendition) =>
    typeof rendition.durationMs === "number" ? [rendition.durationMs] : [],
  );
  return lengths.length === 0 ? null : Math.max(...lengths);
};
