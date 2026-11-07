import { ShieldCheckIcon } from "lucide-react";

import type { Job } from "@/features/generation/types/generation.types";
import { formatCredits, formatDateTime } from "@/lib/utils/format";

export const holdDeadline = (job: Pick<Job, "hold">): string | null => {
  const expiresAt = job.hold?.expiresAt;
  return expiresAt === null || expiresAt === undefined ? null : formatDateTime(expiresAt);
};

export function HeldPanel({ job }: { job: Job }) {
  const deadline = holdDeadline(job);
  const heldAt = job.hold?.heldAt;
  return (
    <section aria-labelledby="held-heading" className="space-y-3 rounded-xl border bg-surface p-6">
      <div className="flex items-start gap-3">
        <ShieldCheckIcon aria-hidden="true" className="mt-1 size-5 shrink-0" />
        <div className="space-y-2">
          <h2 id="held-heading" className="text-xl font-semibold">
            Waiting for a safety review
          </h2>
          <p role="status" className="text-sm text-subtle-foreground">
            A person on the Motionile safety team is checking this request before the video is made.
            Nothing more happens until they finish, and you do not need to do anything.
          </p>
          <p className="text-sm">
            {`The ${formatCredits(job.creditsReserved)} credits held for this video are returned if the request is not approved.`}
          </p>
          {deadline === null ? null : (
            <p className="text-sm text-muted-foreground">
              {`If the review is not finished by ${deadline}, the video is stopped and the credits are returned.`}
            </p>
          )}
          {heldAt === undefined ? null : (
            <p className="text-xs text-muted-foreground">{`Review requested ${formatDateTime(heldAt)}.`}</p>
          )}
        </div>
      </div>
    </section>
  );
}
