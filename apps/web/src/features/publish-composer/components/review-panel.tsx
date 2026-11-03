"use client";

import { Loader2Icon } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { TikTokConsent } from "@/features/publish-composer/components/settings/tiktok-settings";
import { composerErrorMessage } from "@/features/publish-composer/errors";
import type { LimitBlocker } from "@/features/publish-composer/limits";
import type {
  Estimate,
  Publication,
  ReviewResult,
  ScheduleMode,
} from "@/features/publish-composer/types/composer.types";
import { PublicationFailure } from "@/features/publishing/components/publications/publication-failure";
import { platformName } from "@/features/publishing/platforms";
import { formatCredits } from "@/lib/utils/format";

interface ReviewPanelProps {
  result: ReviewResult | null;
  stale: boolean;
  mode: ScheduleMode;
  isReviewing: boolean;
  isPublishing: boolean;
  reviewError: unknown;
  publishError: unknown;
  blockers: readonly LimitBlocker[];
  showTikTokConsent: boolean;
  brandedTikTok: boolean;
  onPublish: () => void;
}

const targetPlatform = (publication: Publication, targetId: string): string => {
  const target = publication.targets.find((item) => item.id === targetId);
  return target === undefined ? "Publication" : platformName(target.platform);
};

function Problems({ result }: { result: ReviewResult }) {
  const { validation, publication } = result;
  if (validation.valid) {
    return (
      <p role="status" className="text-sm text-success">
        Every account passed the checks.
      </p>
    );
  }
  return (
    <div role="alert" className="space-y-2 rounded-md border border-destructive/50 p-3 text-sm">
      <p className="font-medium text-destructive">Fix these before publishing</p>
      <ul className="space-y-1">
        {validation.issues
          .filter((issue) => issue.severity === "error")
          .map((issue) => (
            <li key={`${issue.code}-${issue.field ?? ""}`}>{issue.message}</li>
          ))}
        {validation.targets.flatMap((target) =>
          target.issues
            .filter((issue) => issue.severity === "error")
            .map((issue) => (
              <li key={`${target.targetId}-${issue.code}-${issue.field ?? ""}`}>
                {`${targetPlatform(publication, target.targetId)}: ${issue.message}`}
              </li>
            )),
        )}
      </ul>
    </div>
  );
}

export const heldShortfall = (estimate: Estimate): number =>
  Math.max(0, estimate.heldCredits - estimate.availableCredits);

export const canCoverHold = (estimate: Estimate): boolean =>
  estimate.affordable && heldShortfall(estimate) === 0;

function EstimateTable({ result }: { result: ReviewResult }) {
  const { estimate, publication } = result;
  if (estimate === null) {
    return (
      <p role="alert" className="text-sm text-destructive">
        The cost could not be worked out. Check again in a moment.
      </p>
    );
  }
  const shortfall = heldShortfall(estimate);
  return (
    <div className="space-y-3">
      <table className="w-full text-sm">
        <caption className="sr-only">Credits per account</caption>
        <thead>
          <tr className="text-left text-xs text-muted-foreground">
            <th scope="col" className="py-1 font-normal">
              Account
            </th>
            <th scope="col" className="py-1 text-right font-normal">
              Expected charge
            </th>
            <th scope="col" className="py-1 text-right font-normal">
              Held while publishing
            </th>
          </tr>
        </thead>
        <tbody>
          {estimate.targets.map((target) => (
            <tr key={target.targetId} className="border-t">
              <th scope="row" className="py-2 text-left font-normal">
                {targetPlatform(publication, target.targetId)}
                {target.needsRender ? (
                  <span className="block text-xs text-muted-foreground">
                    {`Includes making the ${target.aspect} version`}
                  </span>
                ) : null}
              </th>
              <td className="py-2 text-right font-mono">{formatCredits(target.totalCredits)}</td>
              <td className="py-2 text-right font-mono">{formatCredits(target.heldCredits)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t font-medium">
            <th scope="row" className="py-2 text-left">
              Total
            </th>
            <td className="py-2 text-right font-mono">{formatCredits(estimate.totalCredits)}</td>
            <td className="py-2 text-right font-mono">{formatCredits(estimate.heldCredits)}</td>
          </tr>
        </tfoot>
      </table>
      <p className="text-xs text-muted-foreground">
        The expected charge is what you pay for posts that are published. The held amount is set
        aside from your balance while publishing runs, and whatever is not charged is released.
      </p>
      <p className="font-mono text-xs text-muted-foreground">
        {`You have ${formatCredits(estimate.availableCredits)} credits`}
      </p>
      {canCoverHold(estimate) ? null : (
        <p role="alert" className="text-sm text-destructive">
          {shortfall > 0
            ? `You need ${formatCredits(shortfall)} more credits to cover what is held while publishing.`
            : "You do not have enough credits for this."}{" "}
          <Link href="/billing/credits" className="underline underline-offset-4">
            Buy credits
          </Link>
        </p>
      )}
    </div>
  );
}

function Blockers({ blockers }: { blockers: readonly LimitBlocker[] }) {
  if (blockers.length === 0) {
    return null;
  }
  return (
    <div className="space-y-2 rounded-md border border-destructive/50 p-3 text-sm">
      <p className="font-medium text-destructive">Publishing is blocked until</p>
      <ul className="space-y-1">
        {blockers.map((blocker) => (
          <li key={`${blocker.accountId}-${blocker.kind}`}>
            {`${blocker.label}: ${blocker.message}`}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ReviewPanel({
  result,
  stale,
  mode,
  isReviewing,
  isPublishing,
  reviewError,
  publishError,
  blockers,
  showTikTokConsent,
  brandedTikTok,
  onPublish,
}: ReviewPanelProps) {
  const ready =
    result !== null &&
    !stale &&
    result.validation.valid &&
    result.estimate !== null &&
    canCoverHold(result.estimate) &&
    blockers.length === 0;
  return (
    <section
      aria-labelledby="review-heading"
      className="space-y-4 rounded-lg border bg-surface p-4"
    >
      <h2 id="review-heading" className="text-lg font-semibold">
        Check and publish
      </h2>
      <p className="text-sm text-muted-foreground">
        Motionile checks every account against its platform&apos;s rules and shows the cost before
        anything is posted.
      </p>
      <Button
        type="submit"
        variant="outline"
        disabled={isReviewing || isPublishing}
        aria-busy={isReviewing}
      >
        {isReviewing ? (
          <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
        ) : null}
        Check and estimate
      </Button>
      {reviewError === null || reviewError === undefined ? null : (
        <p role="alert" className="text-sm text-destructive">
          {composerErrorMessage(reviewError)}
        </p>
      )}
      <Blockers blockers={blockers} />
      {result === null ? null : stale ? (
        <p role="status" className="text-sm text-muted-foreground">
          You changed something since the last check. Check again before publishing.
        </p>
      ) : (
        <div className="space-y-4">
          <Problems result={result} />
          <EstimateTable result={result} />
        </div>
      )}
      {showTikTokConsent ? <TikTokConsent branded={brandedTikTok} /> : null}
      {publishError === null || publishError === undefined ? null : (
        <PublicationFailure error={publishError} message={composerErrorMessage(publishError)} />
      )}
      <Button
        type="button"
        disabled={!ready || isPublishing}
        aria-busy={isPublishing}
        onClick={onPublish}
      >
        {isPublishing ? (
          <Loader2Icon aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
        ) : null}
        {mode === "later" ? "Schedule publication" : "Publish now"}
      </Button>
    </section>
  );
}
