import { zPublicationStatus, zPublicationView, zTargetStatus } from "@motionile/api-contract";
import { z } from "zod";

import type {
  ChipStatus,
  ErrorClass,
  Publication,
  PublicationEvent,
  PublicationStatus,
  PublicationTarget,
  TargetStatus,
} from "@/features/publishing/types/publication.types";
import { formatDateTime } from "@/lib/utils/format";

export const PUBLICATIONS_PATH = "/publications";
export const PUBLICATIONS_PAGE_SIZE = 20;
export const PUBLICATION_POLL_MS = 3_000;
export const MAX_AUTO_RECONCILES = 2;
export const POST_LINK_MIN_CHARS = 12;
export const POST_LINK_MAX_CHARS = 2048;

export const publicationIdSchema = z.uuid();
export const targetIdSchema = z.uuid();

export const publicationStatuses = zPublicationStatus.options;

export const isPostLink = (value: string): boolean => {
  try {
    const url = new URL(value);
    return (
      url.protocol === "https:" && url.hostname !== "" && url.username === "" && url.password === ""
    );
  } catch {
    return false;
  }
};

export const resolveFormSchema = z.object({
  url: z
    .string()
    .trim()
    .min(POST_LINK_MIN_CHARS, "Paste the full link to the post.")
    .max(POST_LINK_MAX_CHARS, "This link is too long.")
    .refine(isPostLink, "Enter the public link to the post, starting with https://."),
});

export type ResolveFormValues = z.infer<typeof resolveFormSchema>;

const publicationEventSchema = z.object({
  type: z.string(),
  publicationId: z.uuid(),
  publicationStatus: zPublicationStatus,
  at: z.iso.datetime({ offset: true }),
  targetId: z.uuid().nullish(),
  targetStatus: z.string().nullish(),
  platform: z.string().nullish(),
  detail: z.record(z.string(), z.union([z.string(), z.number(), z.null()])).nullish(),
});

export const parsePublicationEvent = (raw: string): PublicationEvent | null => {
  try {
    const parsed = publicationEventSchema.safeParse(JSON.parse(raw));
    if (!parsed.success) {
      return null;
    }
    const targetStatus = zTargetStatus.safeParse(parsed.data.targetStatus);
    return {
      type: parsed.data.type,
      publicationId: parsed.data.publicationId,
      publicationStatus: parsed.data.publicationStatus,
      at: parsed.data.at,
      targetId: parsed.data.targetId ?? null,
      targetStatus: targetStatus.success ? targetStatus.data : null,
      platform: parsed.data.platform ?? null,
      detail: parsed.data.detail ?? {},
    };
  } catch {
    return null;
  }
};

export const parsePublicationSnapshot = (raw: string): Publication | null => {
  try {
    const parsed = zPublicationView.safeParse(JSON.parse(raw));
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  }
};

const FINAL_STATUSES: ReadonlySet<PublicationStatus> = new Set([
  "completed",
  "partially_failed",
  "failed",
]);

export const isPublicationSettled = (publication: Publication): boolean => {
  if (publication.status === "cancelled") {
    return true;
  }
  if (!FINAL_STATUSES.has(publication.status) || publication.summary.inFlight > 0) {
    return false;
  }
  return !publication.targets.some(
    (target) => target.status === "unknown" && target.reconcileAttempts < MAX_AUTO_RECONCILES,
  );
};

const retryAtOf = (event: PublicationEvent): string | null => {
  const value = event.detail["retryAt"];
  return typeof value === "string" ? value : null;
};

export const applyPublicationEvent = (
  publication: Publication,
  event: PublicationEvent,
): Publication => ({
  ...publication,
  status: event.publicationStatus,
  targets: publication.targets.map((target) => {
    if (target.id !== event.targetId || event.targetStatus === null) {
      return target;
    }
    return {
      ...target,
      status: event.targetStatus,
      nextAttemptAt: retryAtOf(event) ?? target.nextAttemptAt ?? null,
    };
  }),
});

export const publicationStatusLabels = {
  draft: "Draft",
  scheduled: "Scheduled",
  publishing: "Publishing",
  completed: "Completed",
  partially_failed: "Partly published",
  failed: "Failed",
  cancelled: "Cancelled",
} as const satisfies Record<PublicationStatus, string>;

type BadgeTone = "outline" | "secondary" | "success" | "destructive";

export const publicationStatusVariants = {
  draft: "outline",
  scheduled: "secondary",
  publishing: "secondary",
  completed: "success",
  partially_failed: "destructive",
  failed: "destructive",
  cancelled: "outline",
} as const satisfies Record<PublicationStatus, BadgeTone>;

export const chipLabels = {
  pending: "Pending",
  uploading: "Uploading",
  publishing: "Publishing",
  published: "Published",
  failed: "Failed",
  unknown: "Unknown",
  cancelled: "Cancelled",
  waiting: "Waiting",
} as const satisfies Record<ChipStatus, string>;

export const chipVariants = {
  pending: "outline",
  uploading: "secondary",
  publishing: "secondary",
  published: "success",
  failed: "destructive",
  unknown: "destructive",
  cancelled: "outline",
  waiting: "outline",
} as const satisfies Record<ChipStatus, BadgeTone>;

const IN_FLIGHT_TARGET: ReadonlySet<TargetStatus> = new Set(["pending", "uploading", "publishing"]);

export const isTargetInFlight = (target: PublicationTarget): boolean =>
  IN_FLIGHT_TARGET.has(target.status);

export const dependenciesOf = (
  target: PublicationTarget,
  targets: readonly PublicationTarget[],
): PublicationTarget[] =>
  targets.filter(
    (candidate) => target.dependsOn.includes(candidate.id) && isTargetInFlight(candidate),
  );

export const chipStatus = (
  target: PublicationTarget,
  targets: readonly PublicationTarget[],
): ChipStatus =>
  target.status === "pending" && dependenciesOf(target, targets).length > 0
    ? "waiting"
    : target.status;

export const stageLabels: Readonly<Record<string, string>> = {
  claimed: "Starting",
  rendering: "Preparing the video in the right shape",
  uploading: "Uploading the video",
  uploaded: "Upload finished, publishing next",
  publishing: "Publishing the post",
  waiting: "Waiting to try again",
  unknown: "Checking whether the post went live",
};

export const stageLabel = (stage: string | null | undefined): string | null =>
  stage === null || stage === undefined ? null : (stageLabels[stage] ?? null);

export const warningMessages: Readonly<Record<string, string>> = {
  thumbnail_not_permitted:
    "The video was posted without your thumbnail. The platform only allows custom thumbnails on verified channels.",
  thumbnail_rate_limited:
    "The video was posted without your thumbnail because the platform limited thumbnail changes. Set it on the platform later.",
  thumbnail_failed:
    "The video was posted, but the platform did not accept the thumbnail. Set it on the platform.",
  thumbnail_unavailable: "The video was posted without a thumbnail because none could be prepared.",
  thumbnail_unsupported:
    "The video was posted without a thumbnail because the platform does not accept its file type.",
  captions_failed:
    "The video was posted, but its captions could not be uploaded. Add them on the platform.",
  captions_scope_missing:
    "Captions were skipped because this account has not allowed caption uploads. Reconnect the account to turn them on.",
  captions_too_large:
    "Captions were skipped because the caption file is larger than the platform allows.",
  privacy_forced_private:
    "The post was published as private. The platform limits what apps that are still being reviewed can post publicly.",
  privacy_locked_pending_audit:
    "The post was published as private while Motionile's connection to this platform is still under review.",
  privacy_forced_self_only:
    "The platform limited this post to only you. Change its visibility in the platform's app.",
};

export const warningMessage = (code: string): string =>
  warningMessages[code] ?? `The platform reported a note about this post (${code}).`;

export const errorClassLabels = {
  auth: "Account access problem",
  rate_limited: "The platform asked us to slow down",
  validation: "The platform rejected the content",
  transient: "Temporary problem",
  rejected: "Declined by the platform",
} as const satisfies Record<ErrorClass, string>;

export const errorClassGuidance = {
  auth: "Reconnect this account, then retry.",
  rate_limited: "Motionile tries again when the platform allows it.",
  validation: "Change the post so it meets the platform's rules, then publish again.",
  transient: "The platform had a problem. Retrying usually works.",
  rejected: "The platform refused this post. Read its message below.",
} as const satisfies Record<ErrorClass, string>;

const isValidTimeZone = (timeZone: string): boolean => {
  try {
    new Intl.DateTimeFormat("en-IN", { timeZone });
    return true;
  } catch {
    return false;
  }
};

export const formatInZone = (iso: string, timeZone: string): string => {
  if (!isValidTimeZone(timeZone)) {
    return `${formatDateTime(iso)} (your local time)`;
  }
  const formatted = new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone,
  }).format(new Date(iso));
  return `${formatted} (${timeZone})`;
};

export const canCancelPublication = (publication: Publication): boolean =>
  publication.status === "scheduled" || publication.status === "draft";

export const canRetryTarget = (target: PublicationTarget): boolean => target.status === "failed";

export const canResolveTarget = (target: PublicationTarget): boolean => target.status === "unknown";

export const needsReconnect = (target: PublicationTarget): boolean =>
  target.errorClass === "auth" ||
  target.account?.status === "expired" ||
  target.account?.status === "revoked";
