"use client";

import { useSearchParams } from "next/navigation";

import { Button } from "@/components/ui/button";
import { siteConfig } from "@/config/site";
import { useDeletionStatus } from "@/features/publishing/hooks/use-deletion-status";
import { deletionCodeSchema } from "@/features/publishing/schemas/publishing.schema";
import { ApiError } from "@/lib/api/api-error";
import { formatDateTime } from "@/lib/utils/format";

const { privacyEmail } = siteConfig.contact;

const sourceNames = { meta: "Meta", threads: "Threads" } as const;

const accountsText = (count: number): string =>
  count === 1
    ? "1 connected account was removed"
    : `${String(count)} connected accounts were removed`;

function DeletionProgress({ code }: { code: string }) {
  const status = useDeletionStatus(code);
  if (status.isPending) {
    return (
      <p role="status" className="text-subtle-foreground">
        Checking the status of this request.
      </p>
    );
  }
  if (status.isError) {
    const missing = ApiError.from(status.error).status === 404;
    return (
      <div role="alert" className="space-y-2">
        <p>
          {missing
            ? "We have no request with this code yet. A request from a platform can take a few minutes to arrive, so check again shortly."
            : "We could not check the status of this request. Try again in a moment."}
        </p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            void status.refetch();
          }}
        >
          Check again
        </Button>
      </div>
    );
  }
  const { source, completedAt, accountsRemoved } = status.data;
  return (
    <p role="status">
      {`Completed on ${formatDateTime(completedAt)}. The request came from ${sourceNames[source]} and ${accountsText(accountsRemoved)}.`}
    </p>
  );
}

export function DeletionRequestStatus() {
  const params = useSearchParams();
  const raw = params.get("code");
  if (raw === null) {
    return null;
  }
  const code = deletionCodeSchema.safeParse(raw);
  if (!code.success) {
    return (
      <p role="alert" className="rounded-lg border border-destructive/60 bg-destructive/10 p-4">
        This confirmation code does not look right. Check the link you were given, or email{" "}
        <a href={`mailto:${privacyEmail}`}>{privacyEmail}</a> and we will help.
      </p>
    );
  }
  return (
    <section
      aria-label="Deletion request status"
      className="space-y-2 rounded-lg border bg-surface p-4"
    >
      <p>
        Confirmation code: <code className="font-mono text-foreground">{code.data}</code>
      </p>
      <DeletionProgress code={code.data} />
      <p>
        Keep this code. We delete or anonymise the personal data linked to a deletion request within
        30 days, except the records described under What we retain and why. If you have a question,
        email <a href={`mailto:${privacyEmail}`}>{privacyEmail}</a> and quote this code.
      </p>
    </section>
  );
}
