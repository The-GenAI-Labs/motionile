import Link from "next/link";

import {
  insufficientCreditsOf,
  publicationErrorMessage,
} from "@/features/publishing/publication-errors";
import { formatCredits } from "@/lib/utils/format";

export function PublicationFailure({ error, message }: { error: unknown; message?: string }) {
  const amounts = insufficientCreditsOf(error);
  return (
    <div role="alert" className="space-y-2 text-sm text-destructive">
      <p>{message ?? publicationErrorMessage(error)}</p>
      {amounts === null ? null : (
        <>
          <dl className="grid max-w-xs grid-cols-[1fr_auto] gap-x-4 gap-y-1 font-mono text-foreground">
            <dt className="font-sans text-muted-foreground">Needed to reserve</dt>
            <dd className="text-right">{formatCredits(amounts.required)}</dd>
            <dt className="font-sans text-muted-foreground">Available</dt>
            <dd className="text-right">{formatCredits(amounts.available)}</dd>
            <dt className="font-sans text-muted-foreground">Short by</dt>
            <dd className="text-right">{formatCredits(amounts.shortfall)}</dd>
          </dl>
          <Link
            href="/billing/credits"
            className="rounded-sm text-foreground underline underline-offset-4 outline-none focus-visible:ring-[3px] focus-visible:ring-ring"
          >
            Buy credits
          </Link>
        </>
      )}
    </div>
  );
}
